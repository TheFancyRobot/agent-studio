"""Operator-only team key provisioning. Never register these commands as local API tools."""

import hashlib
import re
import secrets
import subprocess
from pathlib import Path
from uuid import UUID, uuid4

from .storage import read_private, sync_directory, write_private


def arguments(parser):
    commands = parser.add_subparsers(required=True, dest="operation")
    commands.add_parser("id", help="Read the key ID offline").add_argument(
        "--file", type=Path, required=True
    )
    for name in ("issue", "revoke", "check"):
        command = commands.add_parser(name)
        command.add_argument("organization")
        if name == "issue":
            command.add_argument("principal", type=UUID)
            command.add_argument("--output", type=Path, required=True)
            command.add_argument("--hours", type=int, default=24)
        elif name == "revoke":
            command.add_argument("key_id", type=UUID)
        else:
            command.add_argument("project")
            command.add_argument("environment")
            command.add_argument("permission")
            command.add_argument("--file", type=Path, required=True)


def _query(sql, **fields):
    # Keep even the fingerprint out of argv. Only fixed statements and validated values.
    variables = "".join(f"\\set {k} {v}\n" for k, v in fields.items())
    try:
        result = subprocess.run(
            ["psql", "-XqAtw", "-v", "ON_ERROR_STOP=1", "-d", "service=agent-studio"],
            input=(variables + sql).encode(),
            capture_output=True,
            timeout=15,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Check psql, the agent-studio database service and privileges.") from None
    return result.stdout.strip()


def _token(file):
    token = read_private(file, 102)
    if not re.fullmatch(rb"ast_[0-9a-f]{32}_[0-9a-f]{64}", token):
        raise ValueError("Expected a Studio service key file")
    return token


def execute(operation, organization=None, **args):
    if operation == "id":
        print(UUID(_token(args["file"]).split(b"_")[1].decode()))
        return
    if not re.fullmatch("[a-z][a-z0-9_-]{0,62}", organization):
        raise ValueError("Invalid team organization")
    if operation == "revoke":
        result = _query(
            """UPDATE studio.service_keys SET revoked_at = clock_timestamp()
               WHERE org = :'org' AND id = :'id' AND revoked_at IS NULL RETURNING id;""",
            org=organization,
            id=args["key_id"],
        )
        if result != str(args["key_id"]).encode():
            raise ValueError("No matching unrevoked key. Check the organization and key ID.")
        print("Revoked", args["key_id"])
        return
    if operation == "check":
        for field in ("project", "environment", "permission"):
            if not re.fullmatch("[a-z][a-z0-9_.-]{0,62}", args[field]):
                raise ValueError(f"Invalid {field}")
        token = _token(args["file"])
        result = _query(
            """SELECT studio.service_allowed(decode(:'fingerprint','hex'),
               :'org', :'project', :'environment', :'permission');""",
            org=organization,
            fingerprint=hashlib.sha256(token).hexdigest(),
            project=args["project"],
            environment=args["environment"],
            permission=args["permission"],
        )
        if result not in (b"t", b"f"):
            raise ValueError("Unexpected database response")
        print("Allowed" if result == b"t" else "Denied")
        return 0 if result == b"t" else 1

    if not 1 <= args["hours"] <= 8760:
        raise ValueError("Choose a lifetime between 1 and 8760 hours.")
    output = args["output"]
    if any((p / ".git").exists() or (p / "studio.yaml").exists() for p in output.resolve().parents):
        raise ValueError("Choose a private location outside Git and Studio workspaces.")
    key_id = uuid4()
    token = f"ast_{key_id.hex}_{secrets.token_hex(32)}".encode()
    write_private(output, token)
    sync_directory(output.parent)
    try:
        result = _query(
            """INSERT INTO studio.service_keys (id,org,principal,digest,expires_at)
               SELECT :'id',org,id,decode(:'fingerprint','hex'),
                      statement_timestamp() + make_interval(hours => :'hours')
               FROM studio.principals
               WHERE org = :'org' AND id = :'principal' AND kind = 'service' AND NOT disabled
               RETURNING id;""",
            org=organization,
            id=key_id,
            principal=args["principal"],
            hours=args["hours"],
            fingerprint=hashlib.sha256(token).hexdigest(),
        )
    except ValueError as exc:
        raise ValueError(
            f"{exc} Key file created. Issuance uncertain. Check and revoke {key_id}."
        ) from None
    if result != str(key_id).encode():
        raise ValueError(
            f"Key file created but registration unconfirmed. Check service and key ID {key_id}."
        )
    print(key_id)
