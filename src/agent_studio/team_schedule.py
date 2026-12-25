"""Local operator approvals for a dedicated encrypted worker."""

import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from .schema import digest


def arguments(commands):
    prune = commands.add_parser(
        "prune-worker", allow_abbrev=False, help="Preview or remove expired worker launches"
    )
    prune.add_argument("--workspace", type=Path, required=True)
    prune.add_argument("--apply", action="store_true")
    for operation in ("scheduled", "unschedule", "dispatch"):
        cmd = commands.add_parser(operation)
        cmd.add_argument("--workspace", type=Path, required=True)
        if operation == "unschedule":
            cmd.add_argument("job", type=UUID)


def timestamp(value):
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(Z|[+-][0-9]{2}:[0-5][0-9])", value
    ):
        raise ValueError("Include a UTC offset and use whole seconds.")
    try:
        return int(datetime.fromisoformat(value).astimezone(UTC).timestamp())
    except OverflowError:
        raise ValueError("Unsupported schedule date.") from None


def prepare(w):
    if not w.encrypted:
        raise ValueError("Use a dedicated encrypted worker workspace.")
    w.db.execute(
        "CREATE TABLE IF NOT EXISTS team_schedule(job TEXT PRIMARY KEY,due INTEGER,deadline INTEGER,approval TEXT)"
    )
    w.db.execute(
        "CREATE TABLE IF NOT EXISTS team_expiry(key TEXT PRIMARY KEY, expires REAL NOT NULL)"
    )
    w.db.execute("CREATE INDEX IF NOT EXISTS worker_due ON team_expiry(expires,key)")


def prune(w, apply):
    # Keep whole launches and the request IDs that prevent a repeated dispatch.
    batch = []
    held = []
    with w.db:
        w.db.execute("BEGIN IMMEDIATE")
        now = time.time()
        due = w.db.execute(
            "SELECT key FROM team_expiry WHERE expires<=? ORDER BY expires,key LIMIT 10", (now,)
        )
        for (key,) in due:
            ids = w.launch_ids(key)
            if not ids or not key.startswith("team/"):
                raise ValueError("Check the expired worker receipt.")
            referenced = w.db.execute(
                """
                SELECT 1 FROM json_each(?) WHERE value IN (
                    SELECT id FROM pins
                    UNION ALL SELECT json_extract(s.value,'$.run') FROM case_sources, json_each(body) s
                    UNION ALL SELECT r.value FROM change_reviews, json_each(run_ids) r
                ) LIMIT 1
                """,
                (json.dumps(ids),),
            ).fetchone()
            if referenced or any(
                run["actor"] != "team"
                or run["busy"]
                or run["record"]
                or run["launch"]["ids"] != ids
                or run.get("triage")
                or len(run["grades"]) != int(run.get("original_graded", False))
                for run in map(w.get, ids)
            ):
                held.append(key)
                continue
            batch.append((key, ids))
        if apply:
            # Held launches must not starve the rest of the backlog.
            w.db.executemany(
                "UPDATE team_expiry SET expires=? WHERE key=?", ((now + 86400, key) for key in held)
            )
            for key, ids in batch:
                w.db.executemany("DELETE FROM runs WHERE id=?", ((i,) for i in ids))
                w.db.execute("DELETE FROM team_expiry WHERE key=?", (key,))
    return {"eligible": len(batch), "removed": len(batch) if apply else 0, "held": len(held)}


def schedule(w, job, scope, spec, target, at, until, retain_days=None, plan=None):
    prepare(w)
    if not time.time() < at < until:
        raise ValueError("Choose a future start and a later deadline.")
    if target not in w.registry or digest(w.path.read_text()) != spec.revision:
        raise ValueError("Check the configured target and published revision.")
    org, proj, env = scope
    approval = {
        "organization": org,
        "project": proj,
        "environment": env,
        "target": target,
        **spec.model_dump(),
    }
    if retain_days is not None:
        approval["retain_days"] = retain_days
    if plan:
        w.plan_preview(plan, worker_revision=spec.revision)
        approval.update(dataset=plan.dataset, dataset_revision=plan.dataset_revision)
    with w.db:
        if not w.db.execute(
            "INSERT OR IGNORE INTO team_schedule VALUES (?,?,?,?)",
            (job.hex, at, until, json.dumps(approval)),
        ).rowcount:
            raise ValueError("Already scheduled. Inspect the existing approval first.")
    print("Scheduled", job.hex, "on this worker.")


def execute(operation, workspace, job=None, apply=False):
    from .team_jobs import process
    from .workspace import Workspace

    w = Workspace(workspace)
    try:
        prepare(w)
        if operation == "prune-worker":
            print(json.dumps(prune(w, apply)))
            return
        if operation == "scheduled":
            rows = w.db.execute("SELECT * FROM team_schedule ORDER BY due,job")
            print(
                json.dumps(
                    [
                        {
                            "job": i,
                            "at": datetime.fromtimestamp(start, UTC).isoformat(),
                            "until": datetime.fromtimestamp(end, UTC).isoformat(),
                            **json.loads(body),
                        }
                        for i, start, end, body in rows
                    ],
                    indent=2,
                )
            )
            return
        if operation == "unschedule":
            with w.db:
                if not w.db.execute("DELETE FROM team_schedule WHERE job=?", (job.hex,)).rowcount:
                    raise ValueError("No matching local approval.")
            print("Removed local approval for", job.hex)
            return
        if operation != "dispatch":
            raise ValueError("Unknown schedule operation.")
        row = w.db.execute(
            "SELECT job,due,deadline,approval FROM team_schedule WHERE due<=? ORDER BY due,job LIMIT 1",
            (time.time(),),
        ).fetchone()
        if not row:
            result = prune(w, True)
            if result["eligible"] or result["held"]:
                print(json.dumps(result), file=sys.stderr)
            print("No job due.")
            return
        job_id, due, deadline, body = row
        # Consume before dispatch so a failure can never silently retry a paid action.
        with w.db:
            w.db.execute("DELETE FROM team_schedule WHERE job=?", (job_id,))
        if time.time() >= deadline:
            raise ValueError(f"Expired approval for {job_id}. No run started.")
        approval = json.loads(body)
        version = approval.pop("version")
        revision = approval.pop("revision")
        print("Dispatching", job_id, file=sys.stderr, flush=True)
        process(
            w, UUID(job_id), **approval, recover=False, approved=(version, revision, due, deadline)
        )
    finally:
        w.resources.close()
