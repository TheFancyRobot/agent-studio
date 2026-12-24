"""One explicitly approved worker invocation per team job. No automatic retries."""

import asyncio
import json
import os
import time
from contextlib import nullcontext, suppress
from pathlib import Path
from typing import Literal
from uuid import UUID

import sqlcipher3
from cryptography.exceptions import InvalidTag
from pydantic import Field, TypeAdapter

from . import team_projects, team_schedule
from .schema import Name, Schema, digest
from .team import connect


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


class Review(Schema):
    revision: int = Field(ge=0, lt=2**31)
    evidence: str = Field(pattern="^[0-9a-f]{64}$")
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
    worker.add_argument("job", type=UUID)
    worker.add_argument("--workspace", type=Path, required=True)
    worker.add_argument("--organization", required=True)
    worker.add_argument("--project", required=True)
    worker.add_argument("--environment", required=True)
    worker.add_argument("--selection", required=True)
    worker.add_argument("--target", required=True)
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
    if change is not None:
        if change.evidence != evidence or change.revision == 2**31 - 1:
            return None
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
    if action == "review" and not service:
        from psycopg.errors import SerializationFailure

        change = Review.model_validate(body)
        conflict = suppress(SerializationFailure)
    elif action not in ("status", "cancel") or body:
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
        # Older queue installations still support status while awaiting migration 007.
        if (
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
        receipt = Receipt(id=job.hex, version=version, state=state, summary=summary)
        if not preview:
            return None if change else receipt
        selection = unseal(cipher, scope, job, version, Submission, preview[0]).selection
        result = {**receipt.model_dump(), "selection": selection}
        review = summary and job_review(db, cipher, token, scope, job, version, encrypted, change)
        if review:
            result["review"] = review
        elif change:
            return None
        return result


def work(workspace, **args):
    from .workspace import Workspace

    w = Workspace(workspace)
    try:
        process(w, **args)
    finally:
        w.resources.close()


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
):
    import psycopg

    if retain_days is not None and (type(retain_days) is not int or not 1 <= retain_days <= 3650):
        raise ValueError("Choose 1 to 3650 days for local retention.")

    TypeAdapter(Name).validate_python(target, strict=True)
    if (at is None) != (until is None) or (recover and at is not None):
        raise ValueError("Use --at and --until together, without --recover.")
    scope = (organization, project, environment)
    cipher = team_projects.project_cipher()
    try:
        if not w.encrypted:
            raise ValueError("Use a dedicated encrypted worker workspace.")
        with connect("agent-studio-worker") as db:
            row = db.execute("SELECT * FROM studio.claim_job(%s,%s)", (job, recover)).fetchone()
            if not row:
                # Persist automatic cancellation when a submitter lost access.
                db.commit()
                raise ValueError("No eligible job. Check its state and current grants.")
            org, proj, env, version, encrypted, share = row
            if (org, proj, env) != scope:
                raise ValueError("Check the worker scope.")
            spec = unseal(cipher, scope, job, version, Submission, encrypted)
            if spec.selection != selection or spec.version != version:
                raise ValueError("Check the approved selection and published version.")
            if at is not None:
                db.rollback()
                team_schedule.schedule(w, job, scope, spec, target, at, until, retain_days)
                return
            if approved and approved[:2] != (spec.version, spec.revision):
                raise ValueError("Scheduled approval no longer matches this job.")

            key = "team/" + digest([*scope, job.hex, version, spec.revision])
            summary = asyncio.run(
                execute(
                    w, key, spec, target, recover, db.commit, approved[2:] if approved else None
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


async def execute(w, key, spec, target, recover, commit, window=None):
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
    saved = w.db.execute("SELECT ids FROM requests WHERE key=?", (key,)).fetchone()
    if saved:
        # A restored queue can reopen an older claim. Hold evidence until the new confirmation.
        team_schedule.prepare(w)
        with w.db:
            w.db.execute("DELETE FROM team_expiry WHERE key=?", (key,))
        ids = json.loads(saved[0])
    elif recover:
        raise ValueError("No saved launch in this workspace. Never restart an uncertain job.")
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
    for run_id in ids:
        try:
            run = w.get(run_id)
        except ValueError:
            raise ValueError(
                "Local worker evidence unavailable. Check retention and job status before recovery."
            ) from None
        if (
            run["target"] != target
            or run["revision"] != spec.revision
            or run["launch"]["selection"] != spec.selection
        ):
            raise ValueError("Worker evidence does not match the approved job.")
        if run["busy"]:
            w.interrupt(run_id, "interrupted by worker restart")
            run = w.get(run_id)
        results.append(
            Outcome(
                scenario=run["scenario"]["id"],
                execution=run["execution"],
                verdict=run["original_verdict"],
            )
        )
    return Summary(selection=spec.selection, revision=spec.revision, target=target, results=results)
