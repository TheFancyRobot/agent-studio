import asyncio
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

pytest.importorskip("webauthn")
from agent_studio import passkeys, team, team_client, team_jobs, team_projects

ORIGIN = "https://localhost:18788"
USER = "00000000-0000-0000-0000-000000000001"


def test_ceremony_boundary(monkeypatch):
    with pytest.raises(ValueError, match="TLS"):
        team.execute("serve", origin=ORIGIN, cert="", key="")
    for origin in ["http://localhost", "https://user@localhost", ORIGIN + "/", ORIGIN + "?next"]:
        with pytest.raises(ValueError):
            passkeys.create_app(origin)
    client = TestClient(passkeys.create_app(ORIGIN), base_url=ORIGIN)
    assert client.get("/api/project").status_code == 404
    assert client.post("/begin", json={}).status_code == 403
    client.headers["Origin"] = ORIGIN
    assert client.post("/begin", json={}, headers={"Host": "other"}).status_code == 403
    assert (
        client.post("/begin", json={}, headers={"Origin": "https://localhost:1234"}).status_code
        == 403
    )
    assert client.post("/begin", json={"code": "x" * 65536}).status_code == 413
    assert client.post("/finish", json={}).status_code == 401
    response = client.post("/begin", json={})
    assert response.json()["userVerification"] == "required"
    assert response.json()["rpId"] == "localhost"
    assert response.headers["cache-control"] == "no-store"
    assert all(
        x in response.headers["set-cookie"]
        for x in ("HttpOnly", "SameSite=strict", "Secure", "Path=/")
    )
    calls = []
    monkeypatch.setattr(passkeys, "finish", lambda *args: calls.append(args))
    cookie = client.cookies.get(passkeys.FLOW)
    assert client.post("/finish", json={}).status_code == 200
    client.cookies.set(passkeys.FLOW, cookie, domain="localhost.local", path="/")
    assert client.post("/finish", json={}).status_code == 401
    assert len(calls) == 1
    client.post("/begin", json={})
    monkeypatch.setattr(
        passkeys, "time", type("Clock", (), {"monotonic": lambda: time.monotonic() + 121})
    )
    assert client.post("/finish", json={}).status_code == 401
    assert len(calls) == 1


def test_sign_in_capacity_preserves_pending_invitation(monkeypatch):
    from uuid import uuid4

    monkeypatch.setattr(passkeys, "FLOW_LIMIT", 1)
    monkeypatch.setattr(
        passkeys, "registration", lambda code: (b"test", uuid4(), "alice@north", [])
    )
    monkeypatch.setattr(passkeys, "finish", lambda *args: None)
    app = passkeys.create_app(ORIGIN)

    def browser():
        return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})

    enrollment, first, second = browser(), browser(), browser()
    assert enrollment.post("/begin", json={"code": "test"}).status_code == 200
    assert first.post("/begin", json={}).status_code == 200
    assert second.post("/begin", json={}).status_code == 200
    assert first.post("/finish", json={}).status_code == 401
    assert second.post("/finish", json={}).status_code == 200
    assert enrollment.post("/finish", json={}).status_code == 200


@pytest.mark.skipif(not os.getenv("STUDIO_PASSKEY_LAB"), reason="Use scripts/test-passkeys.sh")
def test_team_passkey_lifecycle(monkeypatch):
    import psycopg

    lab = Path(os.environ["STUDIO_PASSKEY_LAB"])
    monkeypatch.setenv("XDG_DATA_HOME", str(lab / "data"))
    assert Path(os.environ["PGSERVICEFILE"]) == lab / "services"
    studio = [str(Path(sys.executable).with_name("agent-studio")), "team"]

    def invite(path, person=USER, expected=0, label="alice"):
        result = subprocess.run(
            [*studio, "invite", "north", person, label, "--output", lab / path],
            capture_output=True,
            check=False,
            text=True,
        )
        assert result.returncode == expected, result.stderr
        if not expected:
            code = (lab / path).read_text()
            assert code not in result.stdout + result.stderr
            assert (lab / path).stat().st_mode & 0o077 == 0
            return code

    with team.connect("agent-studio") as db:
        db.execute("""
        SELECT studio.create_organization('north');
        SELECT studio.create_organization('south');
        INSERT INTO studio.projects VALUES ('north','demo'),('south','demo');
        INSERT INTO studio.environments VALUES ('north','demo','dev'),('north','demo','prod'),('south','demo','dev');
        INSERT INTO studio.principals (org,id,kind) VALUES
          ('north','00000000-0000-0000-0000-000000000001','user'),
          ('south','00000000-0000-0000-0000-000000000001','user'),
          ('north','00000000-0000-0000-0000-000000000002','service');
        INSERT INTO studio.grants VALUES
          ('north','00000000-0000-0000-0000-000000000001','tester','demo','dev'),
          ('south','00000000-0000-0000-0000-000000000001','admin',NULL,NULL);
        """)
    for table in ["accounts", "sessions", "grants", "access_history", "service_keys"]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), team.connect() as db:
            db.execute(f"SELECT * FROM studio.{table}")
    invite("service", USER[:-1] + "2", 2)
    expired = invite("expired")
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.accounts SET expires_at=now()-interval '1 minute'")
        assert not db.execute(
            "SELECT * FROM studio.invited(%s)", (team.digest(expired),)
        ).fetchall()
    old = invite("first")
    code = invite("code")
    invite("code", expected=2)
    client = TestClient(passkeys.create_app(ORIGIN), base_url=ORIGIN, headers={"Origin": ORIGIN})
    assert client.post("/begin", json={"code": expired}).status_code == 401
    assert (
        client.post("/session", json={}, headers={"X-Studio-Context": "different"}).status_code
        == 401
    )
    assert client.post("/begin", json={"code": old}).status_code == 401
    assert client.post("/begin", json={"code": code}).json()["user"]["name"] == "alice@north"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
            "-keyout",
            lab / "key",
            "-out",
            lab / "cert",
        ],
        check=True,
        capture_output=True,
    )
    keys = []
    source = Path("src/agent_studio/studio.yaml")
    with team.connect("agent-studio") as db:
        for org in ("north", "south"):
            key = lab / (org + ".key")
            team_projects.execute("project-key", output=key)
            keys.append(f"{org}={key}")
            for env in ["dev", "prod"] if org == "north" else ["dev"]:
                team_projects.publish(
                    db, team_projects.load_cipher(key), (org, "demo", env), source, 0
                )
    client = TestClient(
        passkeys.create_app(ORIGIN, keys, jobs=True), base_url=ORIGIN, headers={"Origin": ORIGIN}
    )
    client.cookies.set(passkeys.FLOW, "test")
    server = subprocess.Popen(
        [
            *studio,
            "serve",
            "--origin",
            ORIGIN,
            "--key",
            lab / "key",
            "--cert",
            lab / "cert",
            "--project-key",
            keys[0],
            "--jobs",
        ]
    )
    try:
        for _ in range(80):
            assert server.poll() is None
            try:
                httpx.get(ORIGIN, verify=False, trust_env=False, timeout=1).raise_for_status()
                break
            except httpx.ConnectError:
                time.sleep(0.1)
        else:
            pytest.fail("Team server unavailable")
        case_job = asyncio.run(verify_service_access(lab, studio, client))
        subprocess.run(
            ["node", "web/tests/passkeys.mjs", ORIGIN, lab / "code", case_job],
            check=True,
            timeout=50,
        )
        assert client.post("/begin", json={"code": code}).status_code == 401
        with team.connect("agent-studio") as db:
            (token,) = db.execute("SELECT digest FROM studio.sessions").fetchone()
            assert db.execute("SELECT * FROM studio.visible_scopes(%s)", (token,)).fetchall() == [
                ("north", "alice", "demo", "dev")
            ]

            def readable(db, org="north", env="dev"):
                return db.execute(
                    "SELECT version FROM studio.read_project(%s,false,%s,'demo',%s)",
                    (token, org, env),
                ).fetchone()

            def preview(env):
                return db.execute(
                    "SELECT spec FROM studio.job_preview(%s,'north','demo',%s,(SELECT id FROM studio.jobs WHERE org='north' LIMIT 1))",
                    (token, env),
                ).fetchone()

            assert preview("dev") and not preview("prod")
            db.execute("SAVEPOINT cancel_only")
            db.execute(
                "UPDATE studio.roles SET permissions='{project.read,run.cancel}' "
                "WHERE org='north' AND role='tester'"
            )
            assert not preview("dev")
            db.execute("ROLLBACK TO cancel_only")
            assert readable(db) == (1,)
            assert not readable(db, "south") and not readable(db, env="prod")
            updated = lab / "updated.yaml"
            updated.write_text(
                source.read_text().replace("booking: [reschedule, confirm]", "active: [confirm]")
            )
            team_projects.publish(
                db,
                team_projects.load_cipher(lab / "north.key"),
                ("north", "demo", "dev"),
                updated,
                1,
            )
            assert readable(db) == (2,)
        current = team_projects.catalog(
            team_projects.runtime_keys(keys), token, False, ("north", "demo", "dev")
        )
        assert current.version == 2 and current.suites == {"active": ["confirm"]}
        assert current.revision == team_projects.digest(updated.read_text())
        with team.connect("agent-studio") as db:
            db.execute("DELETE FROM studio.grants WHERE org='north'")
            assert not readable(db) and not preview("dev")
            assert db.execute("SELECT * FROM studio.visible_scopes(%s)", (token,)).fetchall() == [
                ("north", "alice", None, None)
            ]
            db.execute("SAVEPOINT before_expiry")
            db.execute("UPDATE studio.sessions SET expires_at=now()-interval '1 minute'")
            assert not db.execute("SELECT * FROM studio.visible_scopes(%s)", (token,)).fetchall()
            db.execute("ROLLBACK TO before_expiry")
            assert db.execute("SELECT * FROM studio.visible_scopes(%s)", (token,)).fetchall()
            db.execute("UPDATE studio.principals SET disabled=true WHERE org='north'")
            db.execute("UPDATE studio.principals SET disabled=false WHERE org='north'")
            assert not db.execute("SELECT * FROM studio.sessions").fetchall()
        with team.connect("agent-studio") as db:
            db.execute("UPDATE studio.principals SET disabled=true WHERE org='north'")
        invite("disabled", expected=2)
        with team.connect("agent-studio") as db:
            db.execute("UPDATE studio.principals SET disabled=false WHERE org='north'")
        invite("other-device")
        subprocess.run(
            ["node", "web/tests/passkeys.mjs", ORIGIN, lab / "other-device", "empty"],
            check=True,
            timeout=50,
        )
        backup = invite("backup")
        assert len(client.post("/begin", json={"code": backup}).json()["excludeCredentials"]) == 2
        subprocess.run([*studio, "reset", "north", USER, "--revoke-all"], check=True)
        with team.connect("agent-studio") as db:
            assert not db.execute("SELECT * FROM studio.passkeys").fetchall()
        assert client.post("/begin", json={"code": backup}).status_code == 401
        recovery = invite("recovery")
        assert client.post("/begin", json={"code": recovery}).json()["excludeCredentials"] == []
        subprocess.run(
            ["node", "web/tests/passkeys.mjs", ORIGIN, lab / "recovery", "empty"],
            check=True,
            timeout=50,
        )

        def history(org, principal=USER, *options):
            return json.loads(
                subprocess.run(
                    [*studio, "history", org, principal, *options],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
            )

        assert history("south") == []
        assert history("north", USER[:-1] + "2") == []
        user_history = history("north", USER, "--requests")
        service_history = history("north", USER[:-1] + "2", "--requests")
        assert history("south", USER, "--requests") == []
        assert user_history[0]["decision"] == "denied"
        for entries, kind in ((user_history, "user"), (service_history, "service")):
            assert {e["kind"] for e in entries} == {kind}
            assert {e["decision"] for e in entries} == {"allowed", "denied"}
            assert any(e["request"] == "catalog" and e["decision"] == "allowed" for e in entries)
            assert all(e["org"] == "north" for e in entries)
            assert any(e["decision"] == "denied" and "project" not in e for e in entries)
            assert all(
                set(e)
                <= {
                    "id",
                    "time",
                    "decision",
                    "org",
                    "kind",
                    "principal",
                    "project",
                    "environment",
                    "permission",
                    "request",
                }
                for e in entries
            )
        assert "private-input" not in json.dumps(service_history)
        with team.connect("agent-studio") as db:
            db.execute(
                "UPDATE studio.access_history SET occurred_at='2000-01-01' WHERE id=%s",
                (user_history[-1]["id"],),
            )

        def prune(org, cutoff, *flags, expected=0):
            result = subprocess.run(
                [*studio, "prune-requests", org, "--before", cutoff, *flags],
                capture_output=True,
                text=True,
                check=False,
            )
            assert result.returncode == expected
            return result.stdout

        prune("north", "2999-01-01", "--apply", expected=2)
        prune("north", "2001-01-01", "--a", expected=2)
        assert "Would delete 1" in prune("north", "2001-01-01")
        assert "Deleted 0" in prune("south", "2001-01-01", "--apply")
        assert "Deleted 1" in prune("north", "2001-01-01", "--apply")
        # At the 100-row limit an older decision can move onto the page after deletion.
        remaining = history("north", USER, "--requests")
        assert remaining[: len(user_history) - 1] == user_history[:-1]
        assert all(entry["id"] != user_history[-1]["id"] for entry in remaining)
        events = history("north")
        assert all(set(e) == {"id", "time", "login", "event"} for e in events)
        assert [e["event"] for e in reversed(events)] == [
            "invited",
            "invited",
            "invited",
            "enrolled",
            "signed_in",
            "session_removed",
            "signed_in",
            "session_removed",
            "invited",
            "enrolled",
            "signed_in",
            "session_removed",
            "signed_in",
            "invited",
            "reset",
            "invited",
            "enrolled",
            "signed_in",
            "session_removed",
            "signed_in",
        ]
        assert {e["login"] for e in events if e["event"] == "invited"} == {"provisioner"}
        assert {e["login"] for e in events if e["event"] == "signed_in"} == {"runtime"}
        with team.connect("agent-studio") as db:
            rows = db.execute("""SELECT previous, replacement FROM studio.access_history
            WHERE relation IN ('accounts','passkeys','sessions')""").fetchall()
            assert len(rows) == len(events)
            assert all(
                (old or new) == {"org": "north", "principal": USER} and not (old and new)
                for old, new in rows
            )
        subprocess.run([*studio, "reset", "north", USER, "--revoke-all"], check=True)
        assert [e["event"] for e in history("north")] == ["reset", *[e["event"] for e in events]]
        reviewer = USER[:-1] + "3"
        with team.connect("agent-studio") as db:
            db.execute("""
                INSERT INTO studio.principals (org,id,kind)
                  VALUES ('north','00000000-0000-0000-0000-000000000003','user');
                INSERT INTO studio.roles VALUES ('north','coordinator','{access.manage}');
                INSERT INTO studio.grants VALUES
                  ('north','00000000-0000-0000-0000-000000000001','tester','demo','dev'),
                  ('north','00000000-0000-0000-0000-000000000001','coordinator','demo','dev'),
                  ('north','00000000-0000-0000-0000-000000000003','reviewer','demo','dev');
                UPDATE studio.summary_limits SET reviews=true,assignments=true
                  WHERE org='north' AND environment='dev';
            """)
        invite("tester")
        invite("reviewer", reviewer, label="bob")
        subprocess.run(
            ["node", "web/tests/review-jobs.mjs", ORIGIN, lab / "tester", lab / "reviewer"],
            check=True,
            timeout=50,
        )
        verify_review_policy(team_projects.runtime_keys(keys), reviewer)
    finally:
        server.terminate()
        server.wait(timeout=10)


def verify_review_policy(keys, reviewer):
    import psycopg

    for service in ("agent-studio-team", "agent-studio-worker"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), team.connect(service) as db:
            db.execute("SELECT * FROM studio.job_reviews")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), team.connect(service) as db:
            db.execute("SELECT * FROM studio.job_traces")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), team.connect(service) as db:
            db.execute("SELECT * FROM studio.job_assignments")
    with team.connect("agent-studio") as db:
        [(job, author, revision, sealed)] = db.execute(
            "SELECT job_id,reviewer,revision,outcome FROM studio.job_reviews"
        ).fetchall()
        assert str(author) == reviewer and revision == 3 and b"cleared" not in sealed
        sessions = dict(
            db.execute("""
            SELECT a.label,s.digest FROM studio.sessions s
              JOIN studio.passkeys k USING (credential) JOIN studio.accounts a USING (handle)
              WHERE org='north'
        """).fetchall()
        )

    scope = ("north", "demo", "dev")

    def request(change=None, who="bob", env=scope):
        return team_jobs.request(
            keys, sessions[who], False, env, job, "review" if change else "status", change or {}
        )

    def trace(env=scope, who="bob"):
        return team_jobs.request(keys, sessions[who], False, env, job, "trace", {})

    original = request()
    assert original["has_trace"] and "trace" not in original
    assert trace()["trace"]["id"] == job.hex
    assert trace(("north", "demo", "prod")) is None
    assert trace(("south", "demo", "dev")) is None
    assert original["review"]["decision"] == "cleared"
    assert request(who="alice")["review"]["can_review"] is False
    edit = {"decision": "pass", "revision": 3, "evidence": original["review"]["evidence"]}
    assert request(edit, "alice") is None

    assignment = original["review"]["assignment"]
    assert assignment == {"can_assign": False, "revision": 3, "state": "mine", "label": None}
    assert request(who="alice")["review"]["assignment"] == {
        **assignment,
        "can_assign": True,
        "state": "other",
        "label": "bob",
    }

    def assign(label, who="alice", env=scope, **changes):
        body = {"reviewer": label, "revision": 3, "evidence": edit["evidence"], **changes}
        return team_jobs.request(keys, sessions[who], False, env, job, "assign", body)

    assert assign(None, "bob") is None
    assert assign(None, revision=2) is None
    assert assign("alice") is None
    assert assign("unknown") is None
    assert assign("bob", env=("south", "demo", "dev")) is None
    assert assign("bob", env=("north", "demo", "prod")) is None
    assert assign("bob", evidence="0" * 64) is None
    assert team_jobs.request(keys, sessions["alice"], True, scope, job, "assign", {}) is None
    with pytest.raises(ValueError):
        assign("bob@north")
    with pytest.raises(ValueError):
        assign("bob", decision="pass")
    with pytest.raises(ValueError):
        team_jobs.Assignment.model_validate({"revision": 3, "evidence": edit["evidence"]})
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.summary_limits SET assignments=false WHERE org='north'")
    assert "assignment" not in request()["review"] and assign(None) is None
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.summary_limits SET assignments=true WHERE org='north'")

    # A grant change between reading the result and saving applies on the next request.
    review = team_jobs.job_review

    def promote(*args):
        with team.connect("agent-studio") as db:
            db.execute(
                "UPDATE studio.grants SET role='reviewer' WHERE org='north' AND principal=%s AND role='tester'",
                (USER,),
            )
        return review(*args)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(team_jobs, "job_review", promote)
        assert request(edit, "alice") is None
    assert request(who="alice")["review"]["can_review"] is True
    assert request(edit, env=("north", "demo", "prod")) is None
    assert request(edit, env=("south", "demo", "dev")) is None
    assert request({**edit, "evidence": "0" * 64}) is None
    assert team_jobs.request(keys, bytes(32), True, scope, job, "review", edit) is None
    with pytest.raises(ValueError):
        request({**edit, "note": "private"})
    assert request()["review"] == original["review"]
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.summary_limits SET reviews=false WHERE org='north'")
    assert "review" not in request() and request(edit) is None and assign("bob") is None
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.summary_limits SET reviews=true,days=0 WHERE org='north'")
    hidden = request()
    assert trace() is None and "has_trace" not in hidden
    assert hidden["summary"] is None and "review" not in hidden and request(edit) is None
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.summary_limits SET days=1 WHERE org='north'")
        db.execute("UPDATE studio.grants SET role='viewer' WHERE principal=%s", (reviewer,))
    assert request() is None and request(edit) is None and trace() is None
    assert assign("bob") is None
    assert request(who="alice")["review"]["assignment"] == {
        **assignment,
        "state": "unavailable",
        "can_assign": True,
    }
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.grants SET role='reviewer' WHERE principal=%s", (reviewer,))

    # Alice commits after Bob opens his snapshot but before his conditional update.
    def save_first(*args):
        patch.setattr(team_jobs, "job_review", review)
        assert request(edit, "alice")["review"]["revision"] == 4
        return review(*args)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(team_jobs, "job_review", save_first)
        assert request({**edit, "decision": "needs_work"}) is None
    saved = request()
    assert saved["review"]["revision"] == 4 and saved["review"]["decision"] == "pass"
    assert saved["summary"] == original["summary"]
    team.execute("reset", organization="north", principal=reviewer)
    assert request() is None
    assert assign("alice") is None
    after_reset = request(who="alice")["review"]
    assert after_reset["assignment"] == {
        "revision": 4,
        "can_assign": True,
        "state": "unassigned",
        "label": None,
    }
    assert after_reset["decision"] == "pass" and after_reset["revision"] == 4
    assert assign("alice", revision=4)["review"]["assignment"]["state"] == "mine"
    with team.connect("agent-studio") as db:
        db.execute(
            "UPDATE studio.jobs SET expires_at=now()-interval '1 second' WHERE id=%s", (job,)
        )
        db.execute(
            "INSERT INTO studio.retention_policy(org,clear_expired_summaries) VALUES ('north',true)"
        )
    expired = request(who="alice")
    assert "review" not in expired
    assert "has_trace" not in expired and trace(who="alice") is None
    assert request({**edit, "revision": 4}, "alice") is None
    assert assign(None, revision=5) is None
    with team.connect() as db:
        db.execute("SELECT studio.prune_expired_summaries()")
    with team.connect("agent-studio") as db:
        assert db.execute("SELECT result FROM studio.jobs WHERE id=%s", (job,)).fetchone() == (
            None,
        )
        assert not db.execute("SELECT FROM studio.job_reviews WHERE job_id=%s", (job,)).fetchall()
        assert not db.execute(
            "SELECT FROM studio.job_assignments WHERE job_id=%s", (job,)
        ).fetchall()
        assert not db.execute("SELECT FROM studio.job_traces WHERE job_id=%s", (job,)).fetchall()


async def verify_service_access(lab, studio, client):
    from mcp import Client

    file = lab / "service-key"
    token = "ast_" + secrets.token_hex(16) + "_" + secrets.token_hex(32)
    team.write_private(file, token.encode())
    with team.connect("agent-studio") as db:
        db.execute(
            """INSERT INTO studio.service_keys (org,principal,digest,expires_at)
        SELECT org,id,%s,now()+interval '1 hour' FROM studio.principals WHERE kind='service'""",
            (team.digest(token),),
        )
        db.execute(
            """INSERT INTO studio.grants SELECT org,id,'tester','demo','dev' FROM studio.principals WHERE kind='service'"""
        )
    route = "/v1/access/north/demo/dev/run.start"
    assert client.get(route).status_code == 401
    client.headers.pop("Origin")
    auth = {"Authorization": "Bearer " + token}
    assert client.get(route, headers=auth).status_code == 401  # flow cookie
    client.cookies.clear()
    assert client.get(route, headers={**auth, "Origin": ORIGIN}).status_code == 401
    assert (
        client.get(
            route, headers={"Authorization": "Bearer " + team.digest(token).hex()}
        ).status_code
        == 401
    )
    response = client.get(route, headers=list(auth.items()) * 2)
    assert response.status_code == 401 and response.headers["www-authenticate"] == "Bearer"
    assert client.get(route, headers={"Authorization": "bearer " + token}).json() is True
    assert client.get(route, headers=auth).json() is True
    assert client.get(route.replace("north", "south"), headers=auth).json() is False
    assert client.get(route.replace("dev", "prod"), headers=auth).json() is False
    assert client.get(route.replace("run.start", "access.manage"), headers=auth).json() is False
    assert client.get(route.replace("run.start", "private-input"), headers=auth).json() is False
    catalog = "/v1/catalog/north/demo/dev"
    assert client.get(catalog).status_code == 401
    response = client.get(catalog, headers=auth)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert set(data) == {"version", "revision", "scenarios", "suites"}
    assert data["scenarios"] == ["reschedule", "confirm"]
    assert data["suites"] == {"booking": ["reschedule", "confirm"]}
    for path in (catalog.replace("north", "south"), catalog.replace("dev", "prod")):
        assert client.get(path, headers=auth).status_code == 404
    for keys in ([], [f"north={lab / 'south.key'}"]):
        other = TestClient(passkeys.create_app(ORIGIN, keys), base_url=ORIGIN)
        assert other.get(catalog, headers=auth).status_code == 404
    client.headers["Origin"] = ORIGIN
    assert client.post("/catalog/north/demo/dev", json={}, headers=auth).status_code == 401
    client.cookies.set(passkeys.SESSION, "test")
    assert client.post("/catalog/north/demo/dev", json={}, headers=auth).status_code == 401
    client.cookies.clear()
    cmd = [
        *studio,
        "check",
        "north",
        "demo",
        "dev",
        "run.start",
        "--origin",
        ORIGIN,
        "--file",
        file,
        "--ca",
        lab / "cert",
    ]
    result = await asyncio.to_thread(
        subprocess.run, cmd, capture_output=True, check=True, text=True
    )
    assert result.stdout.strip() == "Allowed" and token not in result.stderr
    server = team_client.mcp_server(ORIGIN, file, lab / "cert")
    assert {t.name for t in await server.list_tools()} == {
        "check_access",
        "project_catalog",
        "submit_job",
        "job_status",
        "job_trace",
        "cancel_job",
        "recent_jobs",
    }
    read = [*studio, "catalog", "north", "demo", "dev", *cmd[7:]]
    result = await asyncio.to_thread(
        subprocess.run, read, capture_output=True, check=True, text=True
    )
    assert json.loads(result.stdout) == data and token not in result.stderr
    scope = {
        "organization": "north",
        "project": "demo",
        "environment": "dev",
        "permission": "run.start",
    }
    target = {k: v for k, v in scope.items() if k != "permission"}
    async with Client(server) as agent:
        result = await agent.call_tool("project_catalog", target)
        assert not result.is_error and result.structured_content == data
        result = await agent.call_tool("check_access", scope)
        assert not result.is_error and result.content[0].text == "true"
        pending, case_job = await verify_jobs(
            agent, studio, cmd[7:], target, data, lab, client, auth
        )
        with team.connect("agent-studio") as db:
            db.execute("UPDATE studio.service_keys SET revoked_at=now()")
        with team.connect("agent-studio-worker") as db:
            assert not db.execute("SELECT * FROM studio.claim_job(%s,false)", (pending,)).fetchall()
        with team.connect("agent-studio") as db:
            assert db.execute(
                "SELECT state FROM studio.jobs WHERE id=%s", (pending,)
            ).fetchone() == ("cancelled",)
        assert (await agent.call_tool("job_status", {**target, "job": pending})).is_error
        result = await agent.call_tool("check_access", scope)
        assert not result.is_error and result.content[0].text == "false"
        result = await agent.call_tool("project_catalog", target)
        assert result.is_error and token not in str(result)
    result = await asyncio.to_thread(
        subprocess.run, cmd, capture_output=True, check=False, text=True
    )
    assert result.returncode == 1 and result.stdout.strip() == "Denied"
    return case_job


async def verify_jobs(agent, studio, flags, target, catalog, lab, client, auth):
    import psycopg

    from agent_studio.cases import DatasetCommit, DatasetImport
    from agent_studio.storage import keygen
    from agent_studio.workspace import Workspace

    for service in ("agent-studio-team", "agent-studio-worker"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), team.connect(service) as db:
            db.execute("SELECT * FROM studio.jobs")
    with team.connect("agent-studio") as db:
        db.execute("INSERT INTO studio.summary_policy VALUES ('north',7)")
        db.execute("INSERT INTO studio.workers VALUES ('worker','north','demo','dev')")
        db.execute("""
            INSERT INTO studio.summary_limits VALUES
              ('north','demo','prod',0),('south','demo','dev',30),('north','demo','dev',14)
        """)
        assert db.execute("""
            SELECT org,environment,days FROM studio.summary_windows
              WHERE org IN ('north','south') ORDER BY org,environment
        """).fetchall() == [("north", "dev", 7), ("north", "prod", 0)]
    for service in ("agent-studio-team", "agent-studio-worker"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), team.connect(service) as db:
            db.execute("UPDATE studio.summary_limits SET days=3650")
    job = uuid4().hex
    spec = {"selection": "booking", "version": 1, "revision": catalog["revision"]}
    path = f"/v1/jobs/north/demo/dev/{job}/submit"
    assert client.post(path, json=spec, headers=auth).status_code == 403
    client.headers.pop("Origin")
    assert (
        client.post(path, json=spec, headers={**auth, "Cookie": "session=invalid"}).status_code
        == 401
    )
    assert client.post(path, json={**spec, "revision": "0" * 64}, headers=auth).status_code == 404
    assert client.post(path, json={**spec, "target": "other"}, headers=auth).status_code == 404
    assert client.post(path, json={**spec, "dataset": "private"}, headers=auth).status_code == 404
    assert client.post(path.replace("north", "south"), json=spec, headers=auth).status_code == 404
    client.headers["Origin"] = ORIGIN
    worker_key = lab / "workspace-key"
    keygen(worker_key)
    workspace = lab / "workspace"
    env = {k: v for k, v in os.environ.items() if not k.startswith("STUDIO_")}
    env.update(STUDIO_KEY_FILE=str(worker_key), STUDIO_TEAM_KEY_FILE=str(lab / "north.key"))

    async def run(*cmd, expected=0):
        r = await asyncio.to_thread(
            subprocess.run,
            [studio[0], *cmd],
            capture_output=True,
            timeout=20,
            env=env,
            text=True,
            check=False,
        )
        assert r.returncode == expected, r.stderr
        assert "Agent tests" not in r.stdout + r.stderr
        return r.stdout

    await run("init", workspace, "--examples", "--single-file")
    submit = [
        "team",
        "submit",
        "north",
        "demo",
        "dev",
        job,
        "booking",
        "--version",
        "1",
        "--revision",
        spec["revision"],
        *flags,
    ]
    assert json.loads(await run(*submit))["state"] == "accepted"
    # Change policy between the pickup write and return. Roll the exercise back.
    with team.connect("agent-studio") as db:
        db.execute("""
            INSERT INTO studio.workers VALUES (session_user,'north','demo','dev');
            CREATE FUNCTION pg_temp.pause_sharing() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                UPDATE studio.summary_policy SET days=0 WHERE org=NEW.org;
                RETURN NEW;
            END $$;
            CREATE TRIGGER pause_sharing AFTER UPDATE OF state ON studio.jobs
              FOR EACH ROW EXECUTE FUNCTION pg_temp.pause_sharing();
        """)
        claim = "SELECT share FROM studio.claim_job(%s,%s)"
        assert db.execute(claim, (job, False)).fetchone() == (True,)
        assert db.execute("SELECT share_days FROM studio.jobs WHERE id=%s", (job,)).fetchone() == (
            7,
        )
        assert db.execute(claim, (job, True)).fetchone() == (False,)
        assert db.execute("SELECT studio.finish_job(%s,%s)", (job, bytes(29))).fetchone() == (
            False,
        )
        db.rollback()
    args = {**target, "job": job}
    repeat = await agent.call_tool("submit_job", {**args, **spec})
    assert not repeat.is_error and repeat.structured_content["state"] == "accepted"
    assert (await agent.call_tool("submit_job", {**args, **spec, "selection": "confirm"})).is_error
    assert (await agent.call_tool("job_status", args)).structured_content["state"] == "queued"
    work = [
        "team",
        "work",
        job,
        "--workspace",
        workspace,
        "--organization",
        "north",
        "--project",
        "demo",
        "--environment",
        "dev",
        "--target",
        "demo-fixed",
        "--selection",
    ]
    await run(*work, "confirm", expected=2)
    await run(*work[:-2], "", "--selection", "booking", expected=2)
    assert (await agent.call_tool("job_status", args)).structured_content["state"] == "queued"
    schedule = [
        *work,
        "booking",
        "--at",
        "2090-01-01T08:00:00-06:00",
        "--until",
        "2090-01-01T15:00:00Z",
    ]
    await run(*schedule, "--retain-days", "0", expected=2)
    schedule += ["--retain-days", "7"]
    assert "Scheduled" in await run(*schedule)
    await run(*schedule, expected=2)
    dispatch = ["team", "dispatch", "--workspace", workspace]
    assert "No job due" in await run(*dispatch)
    listing = ["team", "scheduled", "--workspace", workspace]
    [approval] = json.loads(await run(*listing))
    assert approval["retain_days"] == 7
    assert approval["job"] == job and approval["at"] == "2090-01-01T14:00:00+00:00"
    await run("team", "unschedule", job, "--workspace", workspace)
    assert json.loads(await run(*listing)) == []
    await run(*schedule)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STUDIO_KEY_FILE", str(worker_key))
        w = Workspace(workspace)
        try:
            with w.db:
                w.db.execute("UPDATE team_schedule SET due=0")
        finally:
            w.resources.close()
    done = json.loads(await run(*dispatch))
    assert "No job due" in await run(*dispatch)
    assert done["state"] == "finished"
    assert [(r["execution"], r["verdict"]) for r in done["summary"]["results"]] == [
        ("completed", "pass")
    ] * 2
    assert (await agent.call_tool("job_status", args)).structured_content == done
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STUDIO_KEY_FILE", str(worker_key))
        w = Workspace(workspace)
        try:
            (expires,) = w.db.execute("SELECT expires FROM team_expiry").fetchone()
            assert 6 * 86400 < expires - time.time() <= 7 * 86400
        finally:
            w.resources.close()
    recent = (await agent.call_tool("recent_jobs", target)).structured_content
    assert recent["can_start"] and recent["can_cancel"] and recent["can_read"]
    assert recent["jobs"][0]["id"] == job and recent["jobs"][0]["selection"] == "booking"
    assert json.loads(await run("team", "recent", "north", "demo", "dev", *flags)) == recent
    await run(*work, "booking", expected=2)
    assert (await agent.call_tool("cancel_job", args)).is_error
    with team.connect("agent-studio") as db:
        spec_bytes, result_bytes = db.execute(
            "SELECT spec,result FROM studio.jobs WHERE id=%s", (job,)
        ).fetchone()
        assert b"booking" not in spec_bytes + result_bytes and b"pass" not in result_bytes
        # A new environment limit hides completed results and blocks a late upload.
        db.execute(
            "UPDATE studio.summary_limits SET days=0 WHERE org='north' AND environment='dev'"
        )
    assert (await agent.call_tool("job_status", args)).structured_content.get("summary") is None
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.jobs SET state='running',result=NULL WHERE id=%s", (job,))
    with team.connect("agent-studio-worker") as db:
        assert db.execute("SELECT share FROM studio.claim_job(%s,true)", (job,)).fetchone() == (
            False,
        )
        assert db.execute("SELECT studio.finish_job(%s,%s)", (job, result_bytes)).fetchone() == (
            False,
        )
    with team.connect("agent-studio") as db:
        db.execute(
            "UPDATE studio.summary_limits SET days=2 WHERE org='north' AND environment='dev'"
        )
    assert json.loads(await run(*work, "booking", "--recover", "--retain-days", "7")) == done
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STUDIO_KEY_FILE", str(worker_key))
        w = Workspace(workspace)
        try:
            assert w.db.execute("SELECT count(*) FROM runs").fetchone() == (2,)
        finally:
            w.resources.close()
    with team.connect("agent-studio") as db:
        assert db.execute(
            """SELECT share_days=7 AND expires_at BETWEEN now()+interval '47 hours'
               AND now()+interval '48 hours' FROM studio.jobs WHERE id=%s""",
            (job,),
        ).fetchone() == (True,)
        db.execute("UPDATE studio.summary_policy SET days=0 WHERE org='north'")
    assert (await agent.call_tool("job_status", args)).structured_content.get("summary") is None
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.summary_policy SET days=7 WHERE org='north'")
        db.execute(
            "UPDATE studio.summary_limits SET days=0 WHERE org='north' AND environment='dev'"
        )
    private = uuid4().hex
    assert not (
        await agent.call_tool(
            "submit_job", {**args, **spec, "job": private, "selection": "confirm"}
        )
    ).is_error
    with team.connect("agent-studio-worker") as db:
        assert (
            db.execute("SELECT * FROM studio.claim_job(%s,false)", (private,)).fetchone()[-1]
            is False
        )
        assert db.execute(
            "SELECT studio.finish_job(%s,%s)", (private, result_bytes)
        ).fetchone() == (False,)
        db.rollback()
    private_run = [*work]
    private_run[2] = private
    assert json.loads(await run(*private_run, "confirm"))["state"] == "finished"
    with team.connect("agent-studio") as db:
        assert db.execute(
            "SELECT state,result,expires_at FROM studio.jobs WHERE id=%s", (private,)
        ).fetchone() == ("finished", None, None)
        db.execute("DELETE FROM studio.summary_limits WHERE org='north' AND environment='dev'")
        db.execute("UPDATE studio.jobs SET state='running' WHERE id=%s", (private,))
        db.execute("UPDATE studio.jobs SET expires_at=now()-interval '1 hour' WHERE id=%s", (job,))
    await run(*private_run, "confirm", "--recover")
    with team.connect("agent-studio") as db:
        assert db.execute(
            "SELECT state,result,expires_at FROM studio.jobs WHERE id=%s", (private,)
        ).fetchone() == ("finished", None, None)
    assert (await agent.call_tool("job_status", args)).structured_content.get("summary") is None
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.jobs SET expires_at=now()+interval '1 hour' WHERE id=%s", (job,))
    # The provider takes the first turn and disconnects before replying.
    requests = []

    async def disconnect(reader, writer):
        try:
            headers = httpx.Headers(
                line.split(b": ", 1)
                for line in (await reader.readuntil(b"\r\n\r\n")).splitlines()[1:]
                if line
            )
            requests.append(json.loads(await reader.readexactly(int(headers["content-length"]))))
        finally:
            writer.close()
            await writer.wait_closed()

    lost = {**args, "job": uuid4().hex}
    assert not (
        await agent.call_tool("submit_job", {**lost, **spec, "selection": "reschedule"})
    ).is_error
    approved = [*work[:2], lost["job"], *work[3:-2], "chat", "--selection", "reschedule"]
    async with await asyncio.start_server(disconnect, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        env.update(STUDIO_TARGET_URL=f"http://127.0.0.1:{port}/v1", STUDIO_TARGET_MODEL="fixture")
        # Fail the result commit after finish_job returns, without rolling back the claim.
        with team.connect("agent-studio") as db:
            db.execute("""
                CREATE FUNCTION studio.reject_finish() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'unconfirmed'; END $$;
                CREATE CONSTRAINT TRIGGER reject_finish AFTER UPDATE ON studio.jobs
                DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.state = 'finished')
                EXECUTE FUNCTION studio.reject_finish()
            """)
        await run(*approved, "--retain-days", "1", expected=2)
        assert (await agent.call_tool("job_status", lost)).structured_content["state"] == "running"
        with team.connect("agent-studio") as db:
            db.execute(
                "DROP TRIGGER reject_finish ON studio.jobs; DROP FUNCTION studio.reject_finish()"
            )
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("STUDIO_KEY_FILE", str(worker_key))
            w = Workspace(workspace)
            try:
                assert w.db.execute("SELECT count(*) FROM team_expiry").fetchone() == (1,)
            finally:
                w.resources.close()
        failure = json.loads(await run(*approved, "--recover"))
        assert failure["state"] == "finished"
        assert failure["summary"]["results"] == [
            {"scenario": "reschedule", "execution": "error", "verdict": "inconclusive"}
        ]
        assert (await agent.call_tool("job_status", lost)).structured_content == failure
        assert len(requests) == 1 and requests[0]["messages"][-1]["role"] == "user"
    share = [
        "team",
        "share-trace",
        lost["job"],
        *work[3:-3],
        "--scenario",
        "reschedule",
        "--attempt",
        "1",
    ]
    await run(*share, expected=2)
    assert (await agent.call_tool("job_trace", lost)).is_error
    with team.connect("agent-studio") as db:
        db.execute("""INSERT INTO studio.summary_limits (org,project,environment,days,traces)
            VALUES ('north','demo','dev',7,true)""")
    preview = json.loads(await run(*share))
    assert not preview["shared"] and preview["trace"]["id"] == lost["job"]
    assert preview["trace"]["file"]["events"] == [
        {"id": 1, "parent": None, "turn": 1, "kind": "caller"}
    ]
    assert (await agent.call_tool("job_trace", lost)).is_error
    await run(*share, "--confirm", "0" * 64, expected=2)
    confirm = [*share, "--confirm", preview["revision"]]
    for _ in range(2):
        assert json.loads(await run(*confirm)) == {**preview, "shared": True}
    assert (await agent.call_tool("job_trace", lost)).structured_content == preview["trace"]
    assert (await agent.call_tool("job_status", lost)).structured_content == failure
    assert (await agent.call_tool("job_trace", {**lost, "environment": "prod"})).is_error
    assert (
        json.loads(await run("team", "trace", "north", "demo", "dev", lost["job"], *flags))
        == preview["trace"]
    )
    with team.connect("agent-studio") as db:
        [(sealed,)] = db.execute("SELECT payload FROM studio.job_traces").fetchall()
        assert b"reschedule" not in sealed and b"caller" not in sealed
        db.execute("UPDATE studio.summary_limits SET traces=false WHERE org='north'")
    await run(*confirm, expected=2)
    assert (await agent.call_tool("job_trace", lost)).is_error
    with team.connect("agent-studio") as db:
        db.execute("UPDATE studio.summary_limits SET traces=true WHERE org='north'")
    env.pop("STUDIO_TARGET_URL")
    env.pop("STUDIO_TARGET_MODEL")
    prune = ["team", "prune-worker", "--workspace", workspace]
    assert json.loads(await run(*prune)) == {"eligible": 0, "removed": 0, "held": 0}
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STUDIO_KEY_FILE", str(worker_key))
        w = Workspace(workspace)
        try:
            with w.db:
                assert w.db.execute("UPDATE team_expiry SET expires=1").rowcount == 1
            before = w.db.execute("SELECT count(*) FROM runs").fetchone()[0]
        finally:
            w.resources.close()
    assert json.loads(await run(*prune)) == {"eligible": 1, "removed": 0, "held": 0}
    assert "No job due" in await run(*dispatch)
    assert json.loads(await run(*prune, "--apply"))["removed"] == 0
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STUDIO_KEY_FILE", str(worker_key))
        w = Workspace(workspace)
        try:
            assert w.db.execute("SELECT count(*) FROM runs").fetchone()[0] == before - 2
            rows = DatasetImport(format="csv", source="id\nprivate-a\nprivate-b")
            revision = w.datasets.preview("private", rows)["revision"]
            w.datasets.commit("private", DatasetCommit(**rows.model_dump(), revision=revision))
        finally:
            w.resources.close()
    cases = {**args, "job": uuid4().hex}
    assert not (
        await agent.call_tool("submit_job", {**cases, **spec, "selection": "confirm"})
    ).is_error
    approve = [*work[:2], cases["job"], *work[3:], "confirm", "--dataset", "private"]
    await run(*approve, expected=2)
    await run(*approve, "--dataset-revision", "0" * 64, expected=2)
    await run(*approve, "--dataset-revision", revision, "--target", "chat", expected=2)
    assert (await agent.call_tool("job_status", cases)).structured_content["state"] == "queued"
    assert "Scheduled" in await run(
        *approve,
        "--dataset-revision",
        revision,
        "--at",
        "2090-01-01T14:00:00Z",
        "--until",
        "2090-01-01T15:00:00Z",
    )
    [approval] = json.loads(await run(*listing))
    assert approval["dataset"] == "private" and approval["dataset_revision"] == revision
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STUDIO_KEY_FILE", str(worker_key))
        w = Workspace(workspace)
        try:
            with w.db:
                w.db.execute("UPDATE team_schedule SET due=0")
        finally:
            w.resources.close()
    receipt = json.loads(await run(*dispatch))
    assert (await agent.call_tool("job_status", cases)).structured_content == receipt
    assert "private" not in json.dumps(receipt) and revision not in json.dumps(receipt)
    assert [r["scenario"] for r in receipt["summary"]["results"]] == ["case-row-1", "case-row-2"]
    assert "No job due" in await run(*dispatch)
    assert (await agent.call_tool("job_status", args)).structured_content == done
    assert (await agent.call_tool("submit_job", {**args, **spec})).structured_content[
        "state"
    ] == "accepted"
    await run(*work, "booking", expected=2)
    with team.connect("agent-studio") as db:
        db.execute("""INSERT INTO studio.roles VALUES ('north','submitter','{project.read,run.start,run.cancel}');
            UPDATE studio.grants SET role='submitter' WHERE org='north' AND principal='00000000-0000-0000-0000-000000000002'""")
    restricted = (await agent.call_tool("recent_jobs", target)).structured_content
    assert restricted == {"can_start": True, "can_cancel": True, "can_read": False, "jobs": []}
    assert (await agent.call_tool("job_status", args)).is_error
    assert (await agent.call_tool("job_status", cases)).is_error
    assert (await agent.call_tool("job_trace", lost)).is_error
    other = {**args, "job": uuid4().hex}
    assert not (await agent.call_tool("submit_job", {**other, **spec})).is_error
    # A successful cancellation and its retries must not reveal a version to a non-reader.
    cancelled = {"id": other["job"], "state": "cancelled"}
    cancel_path = f"/v1/jobs/north/demo/dev/{other['job']}/cancel"
    client.headers.pop("Origin")
    assert client.post(cancel_path, json={}, headers=auth).json() == cancelled
    client.headers["Origin"] = ORIGIN
    assert (await agent.call_tool("cancel_job", other)).structured_content == cancelled
    assert (
        json.loads(await run("team", "cancel", "north", "demo", "dev", other["job"], *flags))
        == cancelled
    )
    with team.connect("agent-studio") as db:
        db.execute(
            "UPDATE studio.roles SET permissions='{run.cancel,evidence.read}' "
            "WHERE org='north' AND role='submitter'"
        )
    assert (await agent.call_tool("cancel_job", other)).structured_content == cancelled
    assert (await agent.call_tool("job_trace", lost)).is_error
    with team.connect("agent-studio") as db:
        db.execute(
            "UPDATE studio.roles SET permissions='{project.read,run.start,run.cancel,evidence.read}' "
            "WHERE org='north' AND role='submitter'"
        )
    assert (await agent.call_tool("job_trace", lost)).structured_content == preview["trace"]
    assert (await agent.call_tool("cancel_job", other)).structured_content == {
        **cancelled,
        "version": 1,
    }
    pending = uuid4().hex
    assert not (await agent.call_tool("submit_job", {**args, **spec, "job": pending})).is_error
    return pending, cases["job"]


def test_rejected_sign_ins_have_fixed_diagnostics(caplog, monkeypatch):
    client = TestClient(passkeys.create_app(ORIGIN), base_url=ORIGIN, headers={"Origin": ORIGIN})
    assert client.post("/begin", json={"code": "secret-invite"}).status_code == 401
    assert client.post("/begin", json={"code": "x" * 65536}).status_code == 413
    assert client.post("/begin", json={}).status_code == 200
    assert client.post("/finish?code=private", json={"id": "secret-id"}).status_code == 401
    assert (
        client.get(
            "/v1/access/private/demo/dev/run.start",
            headers={"Authorization": "Bearer secret-token"},
        ).status_code
        == 401
    )

    def unavailable(code):
        raise passkeys.psycopg.OperationalError("private database diagnostic")

    monkeypatch.setattr(passkeys, "registration", unavailable)
    assert client.post("/begin", json={"code": "ignored"}).status_code == 503
    assert [r.getMessage() for r in caplog.records if r.name == passkeys.__name__] == [
        "Team sign-in rejected at begin.",
        "Team sign-in rejected at begin.",
        "Team sign-in rejected at finish.",
        "Team service credential headers rejected.",
    ]
    assert "secret" not in caplog.text and "private" not in caplog.text


def test_team_retention_opt_in_and_retry(caplog, monkeypatch):
    import threading

    retried = threading.Event()
    calls = []

    closed = threading.Event()

    class Stalled:
        async def execute(self, query):
            await asyncio.Event().wait()

        async def close(self):
            closed.set()

    async def unavailable(**kwargs):
        calls.append(True)
        if len(calls) == 1:
            return Stalled()
        retried.set()
        raise passkeys.psycopg.OperationalError("private database diagnostic")

    monkeypatch.setattr(passkeys.psycopg.AsyncConnection, "connect", unavailable)
    monkeypatch.setattr(passkeys, "RETENTION_TIMEOUT", 0.05)
    monkeypatch.setattr(passkeys, "RETENTION_INTERVAL", 0.01)
    with TestClient(passkeys.create_app(ORIGIN)):
        assert not retried.wait(0.05)
    assert not calls
    with TestClient(passkeys.create_app(ORIGIN, retention=True)):
        assert retried.wait(2)
        assert closed.is_set()
    count = len(calls)
    time.sleep(0.05)
    assert len(calls) == count
    assert "Team request cleanup failed" in caplog.text
    assert "private" not in caplog.text


@pytest.mark.skipif(not os.getenv("STUDIO_PASSKEY_LAB"), reason="Use scripts/test-passkeys.sh")
@pytest.mark.asyncio
async def test_retention_boundaries():
    import psycopg

    assert Path(os.environ["PGSERVICEFILE"]) == Path(os.environ["STUDIO_PASSKEY_LAB"]) / "services"
    with team.connect("agent-studio") as db:
        db.execute("""
        SELECT studio.create_organization('archive');
        SELECT studio.create_organization('keep');
        SELECT studio.create_organization('earlier');
        INSERT INTO studio.retention_policy(org,request_days) VALUES ('archive',7),('earlier',7);
        INSERT INTO studio.access_history (occurred_at,relation,operation,replacement)
          SELECT now() - interval '8 days','requests','allowed','{"org":"archive"}'
          FROM generate_series(1,1001);
        INSERT INTO studio.access_history (occurred_at,relation,operation,replacement) VALUES
          (now() - interval '30 days','requests','allowed','{"org":"earlier"}'),
          (now(),'requests','denied','{"org":"archive"}'),
          (now() - interval '9 days','sessions','signed_in','{"org":"archive"}'),
          (now() - interval '9 days','requests','denied','{"org":"keep"}');
        INSERT INTO studio.projects VALUES ('archive','demo'),('keep','demo');
        INSERT INTO studio.environments VALUES ('archive','demo','dev'),('keep','demo','dev');
        INSERT INTO studio.project_versions(org,project,environment,version,nonce,ciphertext)
          SELECT org,project,environment,1,repeat('n',12)::bytea,repeat('c',17)::bytea
          FROM studio.environments WHERE org IN ('archive','keep');
        INSERT INTO studio.principals(org,kind) VALUES ('archive','service'),('keep','service');
        INSERT INTO studio.jobs(id,org,project,environment,version,principal,spec,state,result,expires_at)
          SELECT gen_random_uuid(),org,'demo','dev',1,id,repeat('s',29)::bytea,'finished',
                 repeat('c',29)::bytea,now()+delta
          FROM studio.principals CROSS JOIN (VALUES (interval '-1 day'),(interval '1 day')) t(delta)
          WHERE org IN ('archive','keep');
        """)
        for days in (0, 3651):
            with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
                db.execute("UPDATE studio.retention_policy SET request_days=%s", (days,))
    with team.connect() as runtime:
        for query in (
            "SELECT * FROM studio.retention_policy",
            "UPDATE studio.retention_policy SET request_days=1",
            "DELETE FROM studio.access_history",
            "UPDATE studio.jobs SET result=NULL",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), runtime.transaction():
                runtime.execute(query)
    with team.connect("agent-studio-worker") as worker:
        for function in ("prune_expired_requests", "prune_expired_summaries"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), worker.transaction():
                worker.execute(f"SELECT studio.{function}()")

    def old_requests():
        return db.execute("""
          SELECT count(*) FROM studio.access_history WHERE relation='requests'
          AND operation='allowed' AND replacement->>'org'='archive'
        """).fetchone()[0]

    with team.connect("agent-studio") as db:
        await passkeys.prune_expired(jobs=True)
        assert old_requests() == 2
        assert db.execute("""
          SELECT count(*) FROM studio.access_history
          WHERE relation='requests' AND replacement->>'org'='earlier'
        """).fetchone() == (0,)
        assert db.execute(
            "SELECT count(result) FROM studio.jobs WHERE org='archive'"
        ).fetchone() == (2,)
        db.execute(
            "UPDATE studio.retention_policy SET clear_expired_summaries=true WHERE org='archive'"
        )
        await passkeys.prune_expired(jobs=True)  # Skip a policy being edited.
        assert old_requests() == 2
        db.commit()
        await passkeys.prune_expired(jobs=False)
        assert old_requests() == 0
        assert db.execute(
            "SELECT count(result) FROM studio.jobs WHERE org='archive'"
        ).fetchone() == (2,)
        await passkeys.prune_expired(jobs=True)
        await passkeys.prune_expired(jobs=True)
        assert db.execute("""
          SELECT org,count(*),count(result),count(result) FILTER (WHERE expires_at>now()),count(spec)
          FROM studio.jobs WHERE org IN ('archive','keep') GROUP BY org ORDER BY org
        """).fetchall() == [("archive", 2, 1, 1, 2), ("keep", 2, 2, 1, 2)]
        assert db.execute("""
          SELECT operation FROM studio.access_history WHERE relation IN ('sessions','requests')
            AND replacement->>'org' IN ('archive','keep') ORDER BY id
        """).fetchall() == [("denied",), ("signed_in",), ("denied",)]
