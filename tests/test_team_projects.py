import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agent_studio import checkouts, definitions, team, team_projects
from agent_studio.schema import digest


def test_empty_project_cannot_replace_a_team_catalog(tmp_path):
    source = tmp_path / "studio.yaml"
    source.write_text("version: 1\nproject: Agent tests\nscenarios: []\n")
    with pytest.raises(ValueError, match="at least one scenario"):
        team_projects.publish(None, None, ("lab", "desk", "demo"), source, 1)


def test_project_binding_and_key_requirements(tmp_path, monkeypatch):
    monkeypatch.delenv("STUDIO_TEAM_KEY_FILE", raising=False)
    with pytest.raises(ValueError, match="STUDIO_TEAM_KEY_FILE"):
        team_projects.project_cipher()
    key = tmp_path / "key"
    monkeypatch.setenv("STUDIO_TEAM_KEY_FILE", str(key))
    team_projects.execute("project-key", output=key)
    assert key.stat().st_mode & 0o077 == 0
    for entries in (["north"], ["../north=x"], [f"north={key}", f"north={key}"]):
        with pytest.raises(ValueError, match="--project-key"):
            team_projects.runtime_keys(entries)
    cipher = team_projects.project_cipher()
    scope = ("north", "demo", "dev")
    nonce = os.urandom(12)
    ciphertext = cipher.encrypt(nonce, b"fiction", team_projects.binding(scope, 1))
    assert team_projects.open_version(cipher, scope, (1, nonce, ciphertext)) == b"fiction"
    for incorrect in [
        ("south", "demo", "dev"),
        ("north", "other", "dev"),
        ("north", "demo", "prod"),
    ]:
        with pytest.raises(ValueError, match="Cannot verify"):
            team_projects.open_version(cipher, incorrect, (1, nonce, ciphertext))
    with pytest.raises(ValueError, match="Cannot verify"):
        team_projects.open_version(cipher, scope, (2, nonce, ciphertext))
    with pytest.raises(ValueError, match="Cannot verify"):
        team_projects.open_version(AESGCM(os.urandom(32)), scope, (1, nonce, ciphertext))
    key.chmod(0o644)
    with pytest.raises(ValueError, match="owner-only"):
        team_projects.project_cipher()


@pytest.mark.skipif(not os.getenv("STUDIO_PASSKEY_LAB"), reason="Use scripts/test-passkeys.sh")
def test_operator_project_history(monkeypatch):
    import psycopg

    lab = Path(os.environ["STUDIO_PASSKEY_LAB"])
    assert Path(os.environ["PGSERVICEFILE"]) == lab / "services"
    with team.connect("agent-studio") as db:
        db.execute("""SELECT studio.create_organization('lab');
        INSERT INTO studio.projects VALUES ('lab','desk');
        INSERT INTO studio.environments VALUES ('lab','desk','demo'),('lab','desk','prod')""")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), team.connect() as db:
        db.execute("SELECT * FROM studio.project_versions")

    def run(*args, expected=0):
        result = subprocess.run(
            [str(Path(sys.executable).with_name("agent-studio")), "team", *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        assert result.returncode == expected, result.stderr
        assert "Agent tests" not in result.stdout + result.stderr
        assert "Traceback" not in result.stderr
        return json.loads(result.stdout) if result.stdout else None

    source = lab / "definition.yaml"
    data = Path("src/agent_studio/studio.yaml").read_bytes()
    source.write_bytes(data)
    key = lab / "team.key"
    run("project-key", "--output", key)
    monkeypatch.setenv("STUDIO_TEAM_KEY_FILE", str(key))
    save = ("publish", "lab", "desk", "demo", "--source", source, "--expected")
    get = ("export", "lab", "desk", "demo", "--output")
    first = run(*save, "0")
    assert first == {"version": 1, "revision": digest(data.decode())}
    assert run(*save, "0") == first
    run(*save, "3", expected=2)
    source.write_bytes(data.replace(b"\n", b"\r\n") + b"#\r\n" * 90000)
    run(*save, "0", expected=2)
    assert run(*save, "1") == {"version": 2, "revision": digest(source.read_text())}
    assert run(*get, lab / "copy")["version"] == 2
    assert (lab / "copy").read_bytes() == source.read_bytes()
    run(*get, lab / "copy", "--version", "1", expected=2)
    assert (lab / "copy").read_bytes() == source.read_bytes()
    assert run(*get, lab / "old", "--version", "1") == first
    assert (lab / "old").read_bytes() == data and (lab / "old").stat().st_mode & 0o077 == 0
    run("export", "lab", "desk", "prod", "--output", lab / "missing", expected=2)
    assert not (lab / "missing").exists()
    for case in ("Agent tests", "!!bool 'Agent tests'", "!!int ''", "!!timestamp x"):
        source.write_text("invalid: " + case)
        run(*save, "2", expected=2)
    with team.connect("agent-studio") as db:
        rows = db.execute(
            "SELECT ciphertext FROM studio.project_versions WHERE org='lab' ORDER BY version"
        ).fetchall()
        assert len(rows) == 2 and all(b"Agent tests" not in row[0] for row in rows)
        db.execute(
            "UPDATE studio.project_versions SET ciphertext=%s WHERE org='lab' AND version=2",
            (rows[0][0],),
        )
    run(*get, lab / "unverified", expected=2)
    assert not (lab / "unverified").exists()
    source.write_bytes(data)
    run(*save, "2", expected=2)

    checkout = lab / "git-project"
    checkouts.initialize(checkout)
    (checkout / "studio.yaml").write_bytes(data)
    preview = definitions.split_checkout(checkout)
    definitions.split_checkout(checkout, preview["revision"])
    with team.connect("agent-studio") as db:
        db.execute("INSERT INTO studio.environments VALUES ('lab','desk','split')")
    published = run("publish", "lab", "desk", "split", "--source", checkout, "--expected", "0")
    assert published == {"version": 1, "revision": digest(definitions.read_checkout(checkout))}
    assert run("export", "lab", "desk", "split", "--output", lab / "joined") == published
    assert (lab / "joined").read_text() == definitions.read_checkout(checkout)

    # Race two first writers against the same empty environment.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    other = lab / "other.yaml"
    other.write_bytes(data + b"\n# Second writer\n")
    start = Barrier(2, timeout=10)

    def publish(path):
        with team.connect("agent-studio") as db:
            start.wait()
            try:
                return team_projects.publish(
                    db, team_projects.project_cipher(), ("lab", "desk", "prod"), path, 0
                )[0]
            except ValueError as error:
                assert "changed" in str(error)
                return 0

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(publish, [source, other])) == [0, 1]
