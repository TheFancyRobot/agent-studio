import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from agent_studio import cli, team, team_checks
from agent_studio.api import create_app
from agent_studio.schema import digest
from agent_studio.verification import GitHubApproval, report
from agent_studio.workspace import init

pytestmark = pytest.mark.skipif(
    not os.getenv("STUDIO_PASSKEY_LAB"), reason="Use scripts/test-passkeys.sh"
)


def owner():
    assert Path(os.environ["PGSERVICEFILE"]) == Path(os.environ["STUDIO_PASSKEY_LAB"]) / "services"
    return team.connect("agent-studio")


def test_shared_workflow_receipts(tmp_path, monkeypatch, capsys):
    import psycopg

    with owner() as db:
        db.execute("""
            SELECT studio.create_organization('checks');
            INSERT INTO studio.github_policies(repository_id,org,login,enabled)
            VALUES ('123','checks','runner',true)
        """)
    for table in ("github_policies", "github_receipts", "access_history"):
        with (
            pytest.raises(psycopg.errors.InsufficientPrivilege),
            team.connect("agent-studio-actions") as db,
        ):
            db.execute(f"SELECT * FROM studio.{table}")
    for service in ("agent-studio-team", "agent-studio-worker"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), team.connect(service) as db:
            db.execute("SELECT studio.claim_github_check('checks','123',NULL,NULL)")
    for key, value in {
        "GITHUB_ACTIONS": "true",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY_ID": "123",
        "GITHUB_SHA": "a" * 64,
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr("sys.argv", ["agent-studio", "github-check"])
    for folder in ("initial", "fresh"):
        init(tmp_path / folder, examples=True)

    def request(method, url, *, json, headers, **kwargs):
        return client.request(
            method, cli.httpx.URL(url).raw_path.decode(), json=json, headers=headers
        )

    monkeypatch.setattr(cli.httpx, "request", request)

    def check(run, expected, **changes):
        monkeypatch.setenv("GITHUB_RUN_ID", str(run))
        monkeypatch.setenv("STUDIO_GITHUB_APPROVAL", json.dumps({**approval, **changes}))
        assert cli.main() == expected
        captured = capsys.readouterr()
        assert captured.err == (
            "Verification unavailable. Check the local service.\n" if expected == 2 else ""
        )
        return json.loads(captured.out) if captured.out else None

    with TestClient(create_app(tmp_path / "initial"), base_url="http://127.0.0.1") as client:
        approval = {
            "organization": "checks",
            "repository_id": "123",
            "commit": "a" * 64,
            "revision": cli.project()["revision"],
            "suite": "booking",
            "target": "demo-fixed",
            "report": "counts",
        }
        for invalid in (None, "", "other"):
            assert check(1, 2, organization=invalid) is None
        assert not cli.runs()

        def unavailable(*args):
            raise psycopg.OperationalError("private database access")

        with monkeypatch.context() as outage:
            outage.setattr(team_checks, "connect", unavailable)
            assert check(1, 2) is None
        assert not cli.runs()
        assert check(1, 0) is None
        with owner() as db:
            db.execute("UPDATE studio.github_policies SET publish_counts=true WHERE org='checks'")
        assert check(2, 1, target="demo") == report(["failed", "passed"], "block")
        assert check(3, 0, report="status") is None
        assert len(cli.runs()) == 6

    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    with TestClient(create_app(tmp_path / "fresh"), base_url="http://127.0.0.1") as client:
        assert not check(1, 0) and not check(3, 0)
        assert check(2, 1, target="demo") == report(["failed", "passed"], "block")
        assert check(2, 1, target="demo", report="status") is None
        assert check(2, 2) is None
        assert check(1, 2, organization="other") is None
        with owner() as db:
            db.execute("UPDATE studio.github_policies SET publish_counts=false WHERE org='checks'")
        assert check(2, 1, target="demo") is None
        assert not cli.runs()

        key = digest(["123", "4", "booking"])
        start = Barrier(2, timeout=5)

        def race():
            start.wait()
            try:
                return team_checks.claim(GitHubApproval(**approval), key, 2)[0]
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            tickets = [pool.submit(race) for _ in range(2)]
        (ticket,) = [f.result() for f in tickets if f.result()]
        assert check(4, 2) is None
        with team.connect("agent-studio-actions") as db:
            assert db.execute(
                "SELECT studio.finish_github_check(%s,0,2,0,0)", (uuid4(),)
            ).fetchone() == (None,)
        with owner() as db:
            assert db.execute("""
              SELECT count(*),count(exit_code),count(passed) FROM studio.github_receipts
            """).fetchone() == (4, 3, 1)
            db.execute("UPDATE studio.github_policies SET enabled=false WHERE org='checks'")
        with team.connect("agent-studio-actions") as db:
            assert db.execute(
                "SELECT studio.finish_github_check(%s,0,2,0,0)", (ticket,)
            ).fetchone() == (None,)
        assert check(1, 2) is None
        assert check(5, 2) is None
        assert not cli.runs()
