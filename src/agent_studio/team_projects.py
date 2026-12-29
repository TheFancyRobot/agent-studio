"""Versioned project definitions. Only an operator can publish or restore source files."""

import json
import os
import re
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import Field

from .schema import Name, Schema, digest, parse
from .storage import read_private, sync_directory, write_private
from .team import connect, require_private_location


def arguments(commands):
    commands.add_parser("project-key", help="Create an external encryption key").add_argument(
        "--output", type=Path, required=True
    )
    for name in ("publish", "export"):
        cmd = commands.add_parser(name)
        for field in ("organization", "project", "environment"):
            cmd.add_argument(field)
        if name == "publish":
            cmd.add_argument("--source", type=Path, required=True)
            cmd.add_argument("--expected", type=int, required=True)
        else:
            cmd.add_argument("--version", type=int)
            cmd.add_argument("--output", type=Path, required=True)


def project_cipher():
    path = os.getenv("STUDIO_TEAM_KEY_FILE")
    if not path:
        raise ValueError("Set STUDIO_TEAM_KEY_FILE to a private team project key.")
    return load_cipher(Path(path))


def load_cipher(path):
    key = read_private(path, 33)
    if len(key) != 32:
        raise ValueError("Expected a 32-byte team project key.")
    return AESGCM(key)


def runtime_keys(entries):
    keys = {}
    for entry in entries:
        org, _, path = entry.partition("=")
        if not re.fullmatch("[a-z][a-z0-9_-]{0,62}", org) or not path or org in keys:
            raise ValueError("Use one --project-key organization=path per organization.")
        keys[org] = load_cipher(Path(path))
    return keys


class Catalog(Schema):
    version: int = Field(gt=0)
    revision: str = Field(pattern="^[a-f0-9]{64}$")
    scenarios: list[Name] = Field(min_length=1, max_length=100)
    suites: dict[Name, list[Name]]


def catalog(keys, token, service, scope):
    cipher = keys.get(scope[0])
    if cipher is None:
        return None
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        row = db.execute(
            "SELECT * FROM studio.read_project(%s,%s,%s,%s,%s)", (token, service, *scope)
        ).fetchone()
    if not row:
        return None
    try:
        text = editor_text(open_version(cipher, scope, row))
        project = parse(text)
        return Catalog(
            version=row[0],
            revision=digest(text),
            scenarios=list(project.resolved),
            suites=project.suites,
        )
    except Exception:  # noqa: BLE001 - never return source or key diagnostics to clients.
        return None


def binding(scope, version):
    return json.dumps(["studio.project.v1", *scope, version], separators=(",", ":")).encode()


def open_version(cipher, scope, row):
    version, nonce, ciphertext = row
    try:
        return cipher.decrypt(nonce, ciphertext, binding(scope, version))
    except InvalidTag:
        raise ValueError(
            "Cannot verify project. Check the team key, scope and database backup."
        ) from None


def editor_text(data):
    # Local editing uses universal newlines. Preserve the original bytes in storage.
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def publish(db, cipher, scope, source, expected):
    if not 0 <= expected < 2**63 - 1:
        raise ValueError("Expected version must be zero or a positive integer.")
    try:
        if source.is_dir():
            from .definitions import read_checkout

            data = read_checkout(source).encode("utf-8")
        else:
            with source.open("rb") as stream:
                data = stream.read(1024001)
        project = parse(editor_text(data))
    except Exception:  # noqa: BLE001 - YAML constructors can echo source in non-YAMLError exceptions.
        raise ValueError(
            "Invalid project. Validate the definition locally before publishing."
        ) from None
    if not project.scenarios:
        raise ValueError("Add at least one scenario before publishing a team project.")
    # Serialize the first publish as well as updates. No implicit overwrite on retry.
    if not db.execute(
        "SELECT 1 FROM studio.environments WHERE (org,project,environment)=(%s,%s,%s) FOR UPDATE",
        scope,
    ).fetchone():
        raise ValueError("Unknown environment.")
    current = fetch(db, scope, None)
    if (
        current
        and open_version(cipher, scope, current) == data
        and expected in (current[0] - 1, current[0])
    ):
        return current[0], data
    if expected != (current[0] if current else 0):
        raise ValueError("Project has changed. Export the latest version and compare it first.")
    version = expected + 1
    nonce = os.urandom(12)
    ciphertext = cipher.encrypt(nonce, data, binding(scope, version))
    db.execute(
        """INSERT INTO studio.project_versions
        (org, project, environment, version, nonce, ciphertext) VALUES (%s,%s,%s,%s,%s,%s)""",
        (*scope, version, nonce, ciphertext),
    )
    return version, data


def fetch(db, scope, version):
    return db.execute(
        """SELECT version,nonce,ciphertext FROM studio.project_versions
        WHERE (org,project,environment)=(%s,%s,%s) AND (%s::bigint IS NULL OR version=%s)
        ORDER BY version DESC LIMIT 1""",
        (*scope, version, version),
    ).fetchone()


def execute(operation, **args):
    if operation == "project-key":
        output = args["output"]
        require_private_location(output)
        write_private(output, AESGCM.generate_key(bit_length=256))
        sync_directory(output.parent)
        return
    import psycopg

    scope = (args["organization"], args["project"], args["environment"])
    if any(not re.fullmatch("[a-z][a-z0-9_-]{0,62}", value) for value in scope):
        raise ValueError("Invalid team scope.")
    if operation == "export":
        require_private_location(args["output"])
    cipher = project_cipher()
    try:
        with connect("agent-studio") as db:
            if operation == "publish":
                version, data = publish(db, cipher, scope, args["source"], args["expected"])
            else:
                row = fetch(db, scope, args["version"])
                if not row:
                    raise ValueError("No matching project version.")
                version = row[0]
                data = open_version(cipher, scope, row)
                write_private(args["output"], data)
                sync_directory(args["output"].parent)
    except psycopg.Error:
        raise ValueError(
            "Project operation unconfirmed. Check the database and latest version before retrying."
        ) from None
    print(json.dumps({"version": version, "revision": digest(editor_text(data))}))
