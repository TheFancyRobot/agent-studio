"""Standalone team preview. Never mount a workstation app or load its workspace here."""

import hashlib
import json
import re
import secrets
from datetime import date
from pathlib import Path
from uuid import UUID

from .startup import has_definition
from .storage import sync_directory, write_private

JOB_ACTIONS = ("submit", "status", "trace", "cancel", "recent")


def arguments(parser):
    from . import team_jobs, team_projects

    commands = parser.add_subparsers(required=True, dest="operation")
    team_projects.arguments(commands)
    team_jobs.arguments(commands)
    serve = commands.add_parser(
        "serve", allow_abbrev=False, help="Start the team sign-in server on loopback"
    )
    serve.add_argument("--origin", required=True)
    serve.add_argument("--cert", required=True)
    serve.add_argument("--key", required=True)
    serve.add_argument("--project-key", action="append", default=[], metavar="ORG=PATH")
    serve.add_argument("--jobs", action="store_true", help="Enable the team job queue")
    serve.add_argument(
        "--retention", action="store_true", help="Apply operator-configured retention every minute"
    )
    for name in ("check", "catalog", "mcp", *JOB_ACTIONS):
        cmd = commands.add_parser(name)
        cmd.add_argument("--origin", required=True)
        cmd.add_argument("--file", type=Path, required=True)
        cmd.add_argument("--ca", type=Path)
        if name != "mcp":
            for field in ("organization", "project", "environment"):
                cmd.add_argument(field)
        if name == "check":
            cmd.add_argument("permission")
        if name in JOB_ACTIONS and name != "recent":
            cmd.add_argument("job", type=UUID)
        if name == "submit":
            cmd.add_argument("selection")
            cmd.add_argument("--version", type=int, required=True)
            cmd.add_argument("--revision", required=True)
    prune = commands.add_parser(
        "prune-requests", allow_abbrev=False, help="Preview or delete old request decisions"
    )
    prune.add_argument("organization")
    prune.add_argument("--before", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD")
    prune.add_argument("--apply", action="store_true")
    for name in ("invite", "reset", "history"):
        cmd = commands.add_parser(name)
        cmd.add_argument("organization")
        cmd.add_argument("principal", type=UUID)
        if name == "invite":
            cmd.add_argument("label")
            cmd.add_argument("--output", type=Path, required=True)
        elif name == "history":
            cmd.add_argument("--requests", action="store_true")
        elif name == "reset":
            cmd.description = (
                "Verify the person, organization and principal first. Reset invalidates all "
                "their passkeys, invitations and sessions in this organization and clears "
                "their reviewer assignments. The principal, grants and decisions remain. "
                "Use team invite to issue a fresh code and confirm sign-in."
            )
            cmd.add_argument("--revoke-all", action="store_true", required=True)


def digest(token):
    return hashlib.sha256(token.encode()).digest()


def connect(service="agent-studio-team"):
    import psycopg

    return psycopg.connect(service=service, connect_timeout=5, options="-c statement_timeout=5000")


def require_private_location(output):
    if any((p / ".git").exists() or has_definition(p) for p in output.resolve().parents):
        raise ValueError("Choose a private location outside Git and Studio workspaces.")


def execute(operation, **args):
    if operation in ("check", "catalog", "mcp", *JOB_ACTIONS):
        from . import team_client

        if operation in JOB_ACTIONS:
            print(team_client.job_request(action=operation, **args).model_dump_json())
            return
        if operation == "mcp":
            team_client.mcp_server(**args).run()
            return
        if operation == "catalog":
            print(team_client.catalog(**args).model_dump_json())
            return
        allowed = team_client.check(**args)
        print("Allowed" if allowed else "Denied")
        return 0 if allowed else 1

    try:
        import psycopg
        import webauthn  # noqa: F401
    except ImportError:
        raise ValueError(f"Install the team extra to run 'team {operation}'.") from None
    if operation in ("publish", "export", "project-key"):
        from . import team_projects

        return team_projects.execute(operation, **args)
    if operation in ("scheduled", "unschedule", "dispatch", "prune-worker"):
        from . import team_schedule

        return team_schedule.execute(operation, **args)
    if operation in ("work", "share-trace"):
        from .team_jobs import work

        return work(operation=operation, **args)
    if operation == "serve":
        from urllib.parse import urlsplit

        import uvicorn

        from .passkeys import create_app

        if not args["cert"].strip() or not args["key"].strip():
            raise ValueError("Team sign-in requires a TLS certificate and private key.")
        uvicorn.run(
            create_app(args["origin"], args["project_key"], args["jobs"], args["retention"]),
            host="127.0.0.1",
            port=urlsplit(args["origin"]).port or 443,
            ssl_certfile=args["cert"],
            ssl_keyfile=args["key"],
            workers=1,
            proxy_headers=False,
            access_log=False,
            limit_concurrency=64,
        )
        return
    org = args["organization"]
    if not re.fullmatch("[a-z][a-z0-9_-]{0,62}", org):
        raise ValueError("Invalid organization")
    try:
        with connect("agent-studio") as db:
            if operation == "prune-requests":
                cutoff = args["before"]
                today = db.execute("SELECT (now() AT TIME ZONE 'UTC')::date").fetchone()[0]
                if cutoff > today:
                    raise ValueError("Choose today or an earlier UTC date.")
                affected = """ FROM studio.access_history WHERE relation='requests'
                    AND replacement->>'org'=%s AND occurred_at < (%s::timestamp AT TIME ZONE 'UTC')"""
                if args["apply"]:
                    count = db.execute("DELETE" + affected, (org, cutoff)).rowcount
                    db.commit()
                    print("Deleted", count, "request decisions for", org)
                else:
                    count = db.execute("SELECT count(*)" + affected, (org, cutoff)).fetchone()[0]
                    print("Would delete", count, "request decisions for", org)
                return
            principal = args["principal"]
            if operation == "history":
                query = (
                    """SELECT id, occurred_at, jsonb_build_object('decision',operation) || replacement
                    FROM studio.access_history
                    WHERE relation='requests' AND replacement->>'org'=%s
                      AND replacement->>'principal'=%s ORDER BY id DESC LIMIT 100"""
                    if args["requests"]
                    else """SELECT id, occurred_at, jsonb_build_object('login',login,'event',operation)
                    FROM studio.access_history
                    WHERE relation IN ('accounts', 'passkeys', 'sessions')
                      AND COALESCE(previous,replacement)->>'org'=%s
                      AND COALESCE(previous,replacement)->>'principal'=%s
                    ORDER BY id DESC LIMIT 100"""
                )
                events = db.execute(query, (org, str(principal)))
                print(
                    json.dumps(
                        [
                            {"id": i, "time": when.isoformat(), **details}
                            for i, when, details in events
                        ],
                        indent=2,
                    )
                )
                return
            if operation == "reset":
                if not db.execute(
                    "DELETE FROM studio.accounts WHERE org=%s AND principal=%s", (org, principal)
                ).rowcount:
                    raise ValueError("No matching account")
                print(
                    "Revoking all passkeys, invitations and sessions and clearing reviewer assignments for",
                    org,
                    principal,
                )
                return
            output = args["output"]
            require_private_location(output)
            code = secrets.token_urlsafe(32)
            result = db.execute(
                """INSERT INTO studio.accounts (org,principal,label,invitation,expires_at)
                SELECT org,id,%s,%s,clock_timestamp()+interval '15 minutes'
                FROM studio.principals WHERE org=%s AND id=%s AND kind='user' AND NOT disabled
                FOR SHARE
                ON CONFLICT (org,principal) DO UPDATE
                SET invitation=excluded.invitation, expires_at=excluded.expires_at
                WHERE studio.accounts.label=excluded.label""",
                (args["label"], digest(code), org, principal),
            )
            if not result.rowcount:
                raise ValueError("Check the enabled user, organization and existing label.")
            write_private(output, code.encode())
            sync_directory(output.parent)
    except psycopg.Error:
        raise ValueError(
            "Team operation unconfirmed. Check the database, label and account before retrying."
        ) from None
    print("Invitation saved for", org, principal, "and valid for 15 minutes.")
