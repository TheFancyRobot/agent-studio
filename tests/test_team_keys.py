import hashlib
import os
import subprocess
import sys
from uuid import UUID

import pytest

from agent_studio import cli

BOT = "00000000-0000-0000-0000-000000000002"


def test_private_service_key(tmp_path, monkeypatch, capsys):
    output = tmp_path / "credential"
    requests = []

    def send(args, *, input, **kwargs):
        requests.append((args, input))
        if b"INSERT" in input:
            return subprocess.CompletedProcess(
                args, 0, input.split(b"\\set id ")[1].splitlines()[0]
            )
        raise subprocess.CalledProcessError(1, args, stderr=input)

    monkeypatch.setattr(subprocess, "run", send)

    def command(*args):
        monkeypatch.setattr(sys, "argv", ["agent-studio", "team-key", *map(str, args)])
        return cli.main()

    assert command("issue", "north", BOT, "--hours", "0", "--output", output) == 2
    assert command("issue", "north\n", BOT, "--output", output) == 2
    assert not output.exists()
    assert command("issue", "north", BOT, "--output", output) is None
    assert UUID(capsys.readouterr().out.strip())
    token = output.read_bytes()
    assert len(token) == 101 and output.stat().st_mode & 0o077 == 0
    assert command("issue", "north", BOT, "--output", output) == 2
    assert output.read_bytes() == token
    for marker in (".git", "studio.yaml"):
        (tmp_path / marker).touch()
        assert command("issue", "north", BOT, "--output", tmp_path / "another") == 2
        assert not (tmp_path / "another").exists()
        (tmp_path / marker).unlink()
    check = ("check", "north", "demo", "dev", "run.start", "--file", output)
    assert command(*check) == 2
    link = tmp_path / "symlink"
    link.symlink_to(output)
    assert command(*check[:-1], link) == 2
    output.chmod(0o644)
    assert command(*check) == 2
    assert len(requests) == 2
    digest = hashlib.sha256(token).hexdigest()
    for args, sql in requests:
        assert token not in sql and digest.encode() in sql
        assert digest not in str(args) and token.decode() not in str(args)
    text = str(capsys.readouterr())
    assert token.decode() not in text and digest not in text


@pytest.mark.skipif(not os.getenv("STUDIO_TEST_CONTAINER"), reason="Use scripts/test-team.sh")
def test_postgres_service_key_rotation(tmp_path, monkeypatch):
    container = os.environ["STUDIO_TEST_CONTAINER"]
    # Only the PostgreSQL process runs inside Docker. Keep the real CLI on the host.
    for user in ("checker", "provisioner"):
        subprocess.run(
            ["docker", "exec", "-i", container, "sh", "-c", f"cat >/tmp/{user}.conf"],
            input=f"[agent-studio]\ndbname=postgres\nuser={user}\n",
            text=True,
            check=True,
        )
    driver = tmp_path / "psql"
    driver.write_text("""#!/bin/sh
exec docker exec -i -e "PGSERVICEFILE=/tmp/$TEST_ROLE.conf" "$STUDIO_TEST_CONTAINER" psql "$@"
""")
    driver.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])

    def run(operation, *args, expected=0):
        result = subprocess.run(
            [
                os.path.join(os.path.dirname(sys.executable), "agent-studio"),
                "team-key",
                operation,
                *args,
            ],
            check=False,
            env={**os.environ, "TEST_ROLE": "checker" if operation == "check" else "provisioner"},
            text=True,
            capture_output=True,
            timeout=25,
        )
        assert result.returncode == expected, result.stderr
        return result.stdout.strip()

    old = tmp_path / "old"
    new = tmp_path / "new"
    key_id = run("issue", "north", BOT, "--output", old, "--hours", "1")
    assert UUID(key_id)
    assert run("check", "north", "demo", "dev", "run.start", "--file", old) == "Allowed"
    assert (
        run("check", "south", "demo", "dev", "evidence.share", "--file", old, expected=1)
        == "Denied"
    )
    assert run("check", "north", "demo", "prod", "run.start", "--file", old, expected=1) == "Denied"
    assert UUID(run("issue", "north", BOT, "--output", new))
    run("revoke", "south", key_id, expected=2)
    assert run("check", "north", "demo", "dev", "run.start", "--file", old) == "Allowed"
    run("revoke", "north", key_id)
    assert run("check", "north", "demo", "dev", "run.start", "--file", old, expected=1) == "Denied"
    assert run("check", "north", "demo", "dev", "run.start", "--file", new) == "Allowed"


def test_no_registration_before_directory_sync(tmp_path, monkeypatch, capsys):
    import stat

    from agent_studio import team_keys

    output = tmp_path / "service"
    sync = os.fsync

    def fail_directory(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("Directory unavailable")
        sync(fd)

    monkeypatch.setattr(os, "fsync", fail_directory)
    monkeypatch.setattr(team_keys, "_query", lambda *a, **k: pytest.fail("premature insert"))
    monkeypatch.setattr(
        sys, "argv", ["agent-studio", "team-key", "issue", "north", BOT, "--output", str(output)]
    )
    assert cli.main() == 2
    assert "Directory unavailable" in capsys.readouterr().err


def test_recover_key_id_after_interruption(tmp_path, monkeypatch, capsys):
    from agent_studio import team_keys

    output = tmp_path / "service"
    registered = []

    def interrupt(query, **fields):
        registered.append(str(fields["id"]))
        raise KeyboardInterrupt

    monkeypatch.setattr(team_keys, "_query", interrupt)
    monkeypatch.setattr(
        sys, "argv", ["agent-studio", "team-key", "issue", "north", BOT, "--output", str(output)]
    )
    with pytest.raises(KeyboardInterrupt):
        cli.main()
    monkeypatch.setattr(sys, "argv", ["agent-studio", "team-key", "id", "--file", str(output)])
    assert cli.main() is None
    assert capsys.readouterr().out.strip() == registered[0]
    assert len(registered) == 1


def test_team_client_limits_destination_and_response(monkeypatch, tmp_path):
    import httpx

    from agent_studio import team_client

    key = tmp_path / "service"
    key.write_bytes(b"ast_" + b"a" * 32 + b"_" + b"b" * 64)
    key.chmod(0o600)
    calls = []

    def redirect(url, **kwargs):
        calls.append(url)
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        assert kwargs["headers"]["Authorization"] == "Bearer " + key.read_text()
        return httpx.Response(302, headers={"Location": "https://untrusted.test/"}, json=True)

    monkeypatch.setattr(httpx, "get", redirect)
    args = (key, None, "north", "demo", "dev", "project.read")
    for origin in ["http://studio.test", "https://other@studio.test", "https://studio.test/a"]:
        with pytest.raises(ValueError):
            team_client.check(origin, *args)
    with pytest.raises(ValueError):
        team_client.check("https://studio.test", *args[:-1], "../")
    assert not calls
    with pytest.raises(ValueError, match="unavailable"):
        team_client.check("https://studio.test", *args)
    assert calls == ["https://studio.test/v1/access/north/demo/dev/project.read"]
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(200, json="true"))
    with pytest.raises(ValueError, match="unavailable"):
        team_client.check("https://studio.test", *args)
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(200, text="true"))
    with pytest.raises(ValueError, match="unavailable"):
        team_client.check("https://studio.test", *args)
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *a, **kw: httpx.Response(
            200, content=b"true\n", headers={"content-type": "application/json; charset=utf-8"}
        ),
    )
    assert team_client.check("https://studio.test", *args) is True

    job = UUID(BOT)
    reply = {"id": job.hex, "state": "cancelled"}
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(200, json=reply))

    def request(action):
        return team_client.job_request("https://studio.test", *args[:-1], action, job)

    assert request("cancel").model_dump() == reply
    with pytest.raises(ValueError, match="unavailable"):
        request("status")
    reply.update(version=1, summary=None)  # Legacy team server
    assert request("cancel").version == 1
