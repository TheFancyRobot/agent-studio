"""One explicitly approved worker invocation per team job. No automatic retries."""

import asyncio
import json
import os
import sys
import time
from contextlib import nullcontext, suppress
from pathlib import Path
from typing import Literal
from uuid import UUID

import sqlcipher3
from cryptography.exceptions import InvalidTag
from pydantic import Field, TypeAdapter

from . import team_projects, team_schedule
from .cases import PlanSelection
from .schema import Name, Schema, digest
from .team import connect
from .traces import TraceFile, redacted_report


class Submission(Schema):
    selection: Name
    version: int = Field(gt=0, lt=2**63)
    revision: str = Field(pattern="^[0-9a-f]{64}$")


class Outcome(Schema):
    scenario: Name
    execution: Literal["completed", "error", "cancelled"]
    verdict: Literal["pass", "fail", "inconclusive", "unjudged"]


class Summary(Schema):
    selection: Name
    revision: str = Field(pattern="^[0-9a-f]{64}$")
    target: Name
    results: list[Outcome] = Field(min_length=1, max_length=100)


class SharedTrace(Schema):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    scenario: Name
    attempt: int = Field(ge=1, le=20)
    file: TraceFile


class ReviewChange(Schema):
    revision: int = Field(ge=0, lt=2**31)
    evidence: str = Field(pattern="^[0-9a-f]{64}$")


class Assignment(ReviewChange):
    reviewer: str | None = Field(pattern="^[a-z][a-z0-9_-]{0,62}$")


class Review(ReviewChange):
    decision: Literal["pass", "needs_work", "inconclusive", "cleared"]


class Receipt(Schema):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    state: Literal["accepted", "queued", "running", "finished", "cancelled"]
    version: int = Field(gt=0)
    summary: Summary | None = None


class Cancellation(Schema):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    state: Literal["cancelled"]
    version: int | None = Field(default=None, gt=0, exclude_if=lambda value: value is None)
    # Older servers include a null summary on cancellation.
    summary: None = Field(default=None, exclude=True)


class Recent(Schema):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    selection: Name
    version: int = Field(gt=0)
    state: Literal["queued", "running", "finished", "cancelled"]
    submitted: str


class Queue(Schema):
    can_start: bool
    can_cancel: bool
    can_read: bool
    jobs: list[Recent] = Field(max_length=20)


def arguments(commands):
    worker = commands.add_parser(
        "work", allow_abbrev=False, help="Approve one queued job on a dedicated encrypted workspace"
    )
    share = commands.add_parser(
        "share-trace", allow_abbrev=False, help="Preview or attach one redacted worker trace"
    )
    for cmd in (worker, share):
        cmd.add_argument("job", type=UUID)
        cmd.add_argument("--workspace", type=Path, required=True)
        for field in ("organization", "project", "environment"):
            cmd.add_argument("--" + field, required=True)
    share.add_argument("--scenario", required=True)
    share.add_argument("--attempt", type=int, required=True)
    share.add_argument("--confirm", metavar="REVISION")
    worker.add_argument("--selection", required=True)
    worker.add_argument("--target", required=True)
    worker.add_argument(
        "--dataset", help="Use local cases. Configured targets require interactive approval."
    )
    worker.add_argument("--dataset-revision", help="Exact saved revision for --dataset")
    worker.add_argument("--recover", action="store_true")
    worker.add_argument(
        "--retain-days",
        type=int,
        help="Expire this job’s local history after confirmation (1–3650 days, off by default)",
    )
    worker.add_argument(
        "--at", type=team_schedule.timestamp, help="Approve a future run, ISO time with offset"
    )
    worker.add_argument(
        "--until", type=team_schedule.timestamp, help="Latest permitted start, ISO time with offset"
    )
    team_schedule.arguments(commands)


def binding(model, scope, job, version):
    return json.dumps(
        ["studio.job.v1", model.__name__, *scope, job.hex, version], separators=(",", ":")
    ).encode()


def seal(cipher, scope, job, version, data):
    nonce = os.urandom(12)
    return nonce + cipher.encrypt(
        nonce, data.model_dump_json().encode(), binding(type(data), scope, job, version)
    )


def unseal(cipher, scope, job, version, model, payload):
    try:
        data = cipher.decrypt(payload[:12], payload[12:], binding(model, scope, job, version))
        return model.model_validate_json(data)
    except (InvalidTag, ValueError):
        raise ValueError("Cannot verify the job. Check the organization key and scope.") from None


def job_review(db, cipher, token, scope, job, version, encrypted, change):
    if not db.execute(
        "SELECT to_regprocedure('studio.job_review(bytea,text,text,text,uuid,bytea,integer,bytea)') IS NOT NULL"
    ).fetchone()[0]:
        return None
    evidence = digest([job.hex, version, encrypted.hex()])
    previous = payload = None
    if change and (change.evidence != evidence or change.revision == 2**31 - 1):
        return None
    if isinstance(change, Review):
        previous = change.revision
        payload = seal(
            cipher, scope, job, version, change.model_copy(update={"revision": previous + 1})
        )
    row = db.execute(
        "SELECT * FROM studio.job_review(%s,%s,%s,%s,%s,%s,%s,%s)",
        (token, *scope, job, encrypted, previous, payload),
    ).fetchone()
    if not row:
        return None
    allowed, revision, saved, data = row
    result = {"can_review": allowed, "revision": revision, "evidence": evidence}
    if data is not None:
        review = unseal(cipher, scope, job, version, Review, data)
        if review.evidence != evidence or review.revision != revision:
            raise ValueError("Review does not match this result.")
        result.update(decision=review.decision, reviewed_at=saved.isoformat())
    assigning = isinstance(change, Assignment)
    if db.execute(
        "SELECT to_regprocedure('studio.review_assignment(bytea,text,text,text,uuid,bytea,integer,text)') IS NOT NULL"
    ).fetchone()[0]:
        row = db.execute(
            "SELECT * FROM studio.review_assignment(%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                token,
                *scope,
                job,
                encrypted,
                change.revision if assigning else None,
                change.reviewer if assigning else None,
            ),
        ).fetchone()
        if row:
            manager, revision, state, label = row
            result["assignment"] = {
                "can_assign": manager,
                "revision": revision,
                "state": state,
                "label": label,
            }
    if assigning and "assignment" not in result:
        return None
    return result


def request(keys, token, service, scope, job, action, body):
    cipher = keys.get(scope[0])
    if cipher is None:
        return None
    if job is None:
        if action != "recent" or body:
            return None
        with connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            grants = db.execute(
                "SELECT * FROM studio.job_permissions(%s,%s,%s,%s,%s)", (token, service, *scope)
            ).fetchone()
            if not grants:
                return None
            start, cancel, read = grants
            rows = (
                db.execute(
                    "SELECT * FROM studio.recent_jobs(%s,%s,%s,%s,%s)", (token, service, *scope)
                ).fetchall()
                if read
                else []
            )
        return Queue(
            can_start=start,
            can_cancel=cancel,
            can_read=read,
            jobs=[
                Recent(
                    id=i.hex,
                    selection=unseal(cipher, scope, i, v, Submission, spec).selection,
                    version=v,
                    state=state,
                    submitted=when.isoformat(),
                )
                for i, state, v, spec, when in rows
            ],
        )
    params = (token, service, *scope, job)
    if action == "submit":
        spec = Submission.model_validate(body)
        project = team_projects.catalog(keys, token, service, scope)
        if (
            not project
            or project.version != spec.version
            or project.revision != spec.revision
            or spec.selection not in project.scenarios
            and spec.selection not in project.suites
        ):
            return None
        payload = seal(cipher, scope, job, spec.version, spec)
        with connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            saved = db.execute(
                "SELECT studio.submit_job(%s,%s,%s,%s,%s,%s,%s,%s)",
                (*params, spec.version, payload),
            ).fetchone()[0]
        if not saved or unseal(cipher, scope, job, spec.version, Submission, saved) != spec:
            return None
        return Receipt(id=job.hex, version=spec.version, state="accepted")
    change = None
    conflict = nullcontext()
    if action in ("review", "assign") and not service:
        from psycopg.errors import SerializationFailure

        change = (Assignment if action == "assign" else Review).model_validate(body)
        conflict = suppress(SerializationFailure)
    elif action not in ("status", "cancel", "trace") or body:
        return None
    # Roll back a competing save before returning the same rejection as a stale revision.
    with conflict, connect() as db:
        if action == "cancel":
            cancelled = db.execute(
                "SELECT state FROM studio.job_status(%s,%s,%s,%s,%s,%s,true)", params
            ).fetchone()
            if not cancelled:
                return None
            # Only the status read enforces both project.read and evidence.read.
            visible = db.execute(
                "SELECT version FROM studio.job_status(%s,%s,%s,%s,%s,%s,false)", params
            ).fetchone()
            return Cancellation(
                id=job.hex, state=cancelled[0], version=visible[0] if visible else None
            )
        # Read the result and all review permissions from a single grant snapshot.
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        attachment = None
        if (not service or action == "trace") and db.execute(
            "SELECT to_regprocedure('studio.job_trace(bytea,boolean,text,text,text,uuid)') IS NOT NULL"
        ).fetchone()[0]:
            row = db.execute("SELECT * FROM studio.job_trace(%s,%s,%s,%s,%s,%s)", params).fetchone()
            if row:
                *row, attachment = row
        elif action == "trace":
            return None
        # Older queue installations still support status while awaiting migration 007.
        elif (
            not service
            and db.execute(
                "SELECT to_regprocedure('studio.job_preview(bytea,text,text,text,uuid)') IS NOT NULL"
            ).fetchone()[0]
        ):
            row = db.execute(
                "SELECT * FROM studio.job_preview(%s,%s,%s,%s,%s)", (token, *scope, job)
            ).fetchone()
        else:
            row = db.execute(
                "SELECT * FROM studio.job_status(%s,%s,%s,%s,%s,%s,false)", params
            ).fetchone()
        if not row:
            return None
        state, version, encrypted, *preview = row
        summary = (
            unseal(cipher, scope, job, version, Summary, encrypted)
            if state == "finished" and encrypted is not None
            else None
        )
        if action == "trace":
            if not summary or attachment is None:
                return None
            shared = unseal(
                cipher, (*scope, digest(encrypted.hex())), job, version, SharedTrace, attachment
            )
            if shared.id != job.hex or shared.scenario not in {r.scenario for r in summary.results}:
                return None
            if service:
                return shared
        receipt = Receipt(id=job.hex, version=version, state=state, summary=summary)
        if not preview:
            return None if change else receipt
        selection = unseal(cipher, scope, job, version, Submission, preview[0]).selection
        result = {**receipt.model_dump(), "selection": selection}
        if summary and attachment is not None:
            result["has_trace"] = True
            if action == "trace":
                result["trace"] = shared.model_dump()
        review = summary and job_review(db, cipher, token, scope, job, version, encrypted, change)
        if review:
            result["review"] = review
        elif change:
            return None
        return result


def launch_key(scope, job, version, revision):
    return "team/" + digest([*scope, job.hex, version, revision])


def worker_labels(run, row):
    if case := run.get("case"):
        # Keep dataset names, revisions and stable case identifiers on the worker.
        return case["template"], f"case-row-{row}"
    return run["launch"]["selection"], run["scenario"]["id"]


def worker_trace(w, scope, job, version, summary, scenario, attempt):
    if not w.encrypted:
        raise ValueError("Use a dedicated encrypted worker workspace.")
    ids = w.launch_ids(launch_key(scope, job, version, summary.revision))
    invalid = "Check the worker workspace, job and scenario against the published result."
    if len(ids) != len(summary.results):
        raise ValueError(invalid)
    for row, (run_id, outcome) in enumerate(zip(ids, summary.results, strict=True), 1):
        if outcome.scenario != scenario:
            continue
        run = w.get(run_id)
        if (
            run["actor"] != "team"
            or run["launch"]["ids"] != ids
            or worker_labels(run, row) != (summary.selection, scenario)
            or run["revision"] != summary.revision
            or run["target"] != summary.target
            or run["execution"] != outcome.execution
            or run["original_verdict"] != outcome.verdict
        ):
            raise ValueError(invalid)
        return SharedTrace(
            id=job.hex,
            scenario=scenario,
            attempt=attempt,
            file=redacted_report(run, attempt),
        )
    raise ValueError(invalid)


def share_trace(w, job, organization, project, environment, scenario, attempt, confirm):
    import psycopg

    scope = (organization, project, environment)
    cipher = team_projects.project_cipher()
    query = "SELECT * FROM studio.share_trace(%s,%s,%s,%s,%s,%s)"
    try:
        with connect("agent-studio-worker") as db:
            row = db.execute(query, (*scope, job, None, None)).fetchone()
        if not row:
            raise ValueError("Check the worker, sharing policy and result expiry.")
        version, encrypted, existing = row
        summary = unseal(cipher, scope, job, version, Summary, encrypted)
        trace = worker_trace(w, scope, job, version, summary, scenario, attempt)
        bound = (*scope, digest(encrypted.hex()))
        revision = digest([*bound, version, trace.model_dump()])
        if confirm is not None:
            if confirm != revision:
                raise ValueError("Preview this job and trace again before sharing.")
            payload = seal(cipher, bound, job, version, trace)
            with connect("agent-studio-worker") as db:
                row = db.execute(query, (*scope, job, encrypted, payload)).fetchone()
                if not row or row[0] != version or row[2] is None:
                    raise ValueError("Result or sharing policy changed. Check the job again.")
                existing = row[2]
        if (
            existing is not None
            and unseal(cipher, bound, job, version, SharedTrace, existing) != trace
        ):
            raise ValueError("This job already has a different trace.")
    except psycopg.Error:
        raise ValueError(
            "Trace unconfirmed. Check migration 013 and preview the same job again."
        ) from None
    print(
        json.dumps(
            {
                "scope": scope,
                "version": version,
                "trace": trace.model_dump(),
                "revision": revision,
                "shared": existing is not None,
            }
        )
    )


def work(workspace, *, operation="work", **args):
    from .workspace import Workspace

    w = Workspace(workspace)
    try:
        if operation == "share-trace":
            return share_trace(w, **args)
        process(w, **args)
    finally:
        w.resources.close()


def confirm_cases(w, plan, job, scope, spec, share):
    if not all(stream and stream.isatty() for stream in (sys.stdin, sys.stderr)):
        raise ValueError("Review configured case targets in a private interactive terminal.")
    # Resolving a missing value can identify the private row in a validation error.
    preview = w.plan_preview(plan, worker_revision=spec.revision)
    # Escape case and provider text, and reserve stdout for the job receipt.
    count = preview["external_attempts"]
    print(
        json.dumps(
            {
                "job": job.hex,
                "scope": scope,
                "published_version": spec.version,
                "share_summary": share,
                **preview,
            },
            indent=2,
        ),
        file=sys.stderr,
    )
    print(
        f"Up to {count} attempts can send data, incur charges and invoke tools. "
        f"Type start {count} to approve this job: ",
        file=sys.stderr,
        end="",
        flush=True,
    )
    try:
        if input().strip() == f"start {count}":
            return preview["preview"]
    except (EOFError, OSError):
        pass
    raise ValueError("External attempts were not confirmed. No tests started.")


def process(
    w,
    job,
    organization,
    project,
    environment,
    selection,
    target,
    recover,
    at=None,
    until=None,
    approved=None,
    retain_days=None,
    dataset=None,
    dataset_revision=None,
):
    import psycopg

    if retain_days is not None and (type(retain_days) is not int or not 1 <= retain_days <= 3650):
        raise ValueError("Choose 1 to 3650 days for local retention.")

    TypeAdapter(Name).validate_python(target, strict=True)
    plan = None
    if dataset is not None or dataset_revision is not None:
        plan = PlanSelection(
            selection=selection,
            targets=[target],
            dataset=dataset,
            dataset_revision=dataset_revision,
        )
        if plan.external_targets and (at is not None or approved is not None):
            raise ValueError(
                "Cannot schedule configured case targets. Approve one job interactively."
            )
    if (at is None) != (until is None) or (recover and at is not None):
        raise ValueError("Use --at and --until together, without --recover.")
    scope = (organization, project, environment)
    cipher = team_projects.project_cipher()
    try:
        if not w.encrypted:
            raise ValueError("Use a dedicated encrypted worker workspace.")
        with connect("agent-studio-worker") as db:

            def claim():
                row = db.execute("SELECT * FROM studio.claim_job(%s,%s)", (job, recover)).fetchone()
                if not row:
                    # Persist automatic cancellation when a submitter lost access.
                    db.commit()
                    raise ValueError("No eligible job. Check its state and current grants.")
                return row

            row = claim()
            org, proj, env, version, encrypted, share = row
            if (org, proj, env) != scope:
                raise ValueError("Check the worker scope.")
            spec = unseal(cipher, scope, job, version, Submission, encrypted)
            if spec.selection != selection or spec.version != version:
                raise ValueError("Check the approved selection and published version.")
            if at is not None:
                db.rollback()
                team_schedule.schedule(w, job, scope, spec, target, at, until, retain_days, plan)
                return
            if approved and approved[:2] != (spec.version, spec.revision):
                raise ValueError("Scheduled approval no longer matches this job.")

            key = launch_key(scope, job, version, spec.revision)
            confirmed = None
            if plan and plan.external_targets and not recover and not w.launch_ids(key):
                # Leave the job cancellable while the operator reviews the resolved rows.
                db.rollback()
                confirmed = confirm_cases(w, plan, job, scope, spec, share)
                if claim() != row:
                    raise ValueError("Job or sharing changed. Review the job again.")
            summary = asyncio.run(
                execute(
                    w,
                    key,
                    spec,
                    target,
                    recover,
                    db.commit,
                    approved[2:] if approved else None,
                    plan=plan,
                    confirmed=confirmed,
                )
            )
        payload = seal(cipher, scope, job, version, summary) if share else None
        with connect("agent-studio-worker") as db:
            if not db.execute("SELECT studio.finish_job(%s,%s)", (job, payload)).fetchone()[0]:
                raise ValueError("Result not accepted. Check the original job and worker.")
    except psycopg.Error:
        raise ValueError("Job state unconfirmed. Check its status before recovery.") from None
    # The queue commit must succeed before this worker can expire recovery evidence.
    if retain_days is not None:
        try:
            team_schedule.prepare(w)
            with w.db:
                w.db.execute(
                    "INSERT OR REPLACE INTO team_expiry VALUES (?,?)",
                    (key, time.time() + retain_days * 86400),
                )
        except sqlcipher3.DatabaseError:
            raise ValueError(
                "Job finished. Local retention unconfirmed. Check the worker workspace."
            ) from None
    print(Receipt(id=job.hex, state="finished", version=version, summary=summary).model_dump_json())


async def execute(w, key, spec, target, recover, commit, window=None, *, plan=None, confirmed=None):
    def check_window():
        if window and not window[0] <= time.time() < window[1]:
            raise ValueError("Outside the approved window. Check job status before recovery.")

    def before_dispatch():
        # Once local evidence exists, retain a durable claim even if the commit runs late.
        commit()
        check_window()

    check_window()
    if not target:
        raise ValueError("Choose an explicit worker target.")
    if plan and (not plan.dataset or plan.selection != spec.selection or plan.targets != [target]):
        raise ValueError("Check the case plan against the approved job.")
    ids = w.launch_ids(key, digest(plan.model_dump()) if plan else None)
    if ids:
        # A restored queue can reopen an older claim. Hold evidence until the new confirmation.
        team_schedule.prepare(w)
        with w.db:
            w.db.execute("DELETE FROM team_expiry WHERE key=?", (key,))
    elif recover:
        raise ValueError("No saved launch in this workspace. Never restart an uncertain job.")
    else:
        if plan:
            ids = w.launch_worker_cases(key, plan, spec.revision, before_dispatch, confirmed)
        else:
            ids = w.launch(
                spec.selection,
                "",
                target,
                False,
                key,
                actor="team",
                revision=spec.revision,
                before_dispatch=before_dispatch,
            )
        await asyncio.gather(*(w.jobs[i] for i in ids), return_exceptions=True)
    results = []
    for row, run_id in enumerate(ids, 1):
        try:
            run = w.get(run_id)
        except ValueError:
            raise ValueError(
                "Local worker evidence unavailable. Check retention and job status before recovery."
            ) from None
        selection, scenario = worker_labels(run, row)
        if (
            run["actor"] != "team"
            or run["launch"]["ids"] != ids
            or run["target"] != target
            or run["revision"] != spec.revision
            or selection != spec.selection
            or bool(run.get("case")) != bool(plan)
        ):
            raise ValueError("Worker evidence does not match the approved job.")
        if run["busy"]:
            w.interrupt(run_id, "interrupted by worker restart")
            run = w.get(run_id)
        results.append(
            Outcome(
                scenario=scenario,
                execution=run["execution"],
                verdict=run["original_verdict"],
            )
        )
    return Summary(selection=spec.selection, revision=spec.revision, target=target, results=results)
