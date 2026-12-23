import asyncio
import os
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agent_studio import storage, team_jobs
from agent_studio.workspace import Workspace, init


def test_request_binding():
    spec = team_jobs.Submission(version=1, revision="1" * 64, selection="booking")
    cipher = AESGCM(os.urandom(32))
    scope = ("north", "desk", "dev")
    job = uuid4()
    payload = team_jobs.seal(cipher, scope, job, 1, spec)
    assert team_jobs.unseal(cipher, scope, job, 1, team_jobs.Submission, payload) == spec
    for params in [
        (scope, uuid4(), 1, team_jobs.Submission),
        (("south", "desk", "dev"), job, 1, team_jobs.Submission),
        (scope, job, 2, team_jobs.Submission),
        (scope, job, 1, team_jobs.Summary),
    ]:
        with pytest.raises(ValueError, match="verify"):
            team_jobs.unseal(cipher, *params, payload)


def test_uncertain_claim_never_dispatches(tmp_path, monkeypatch):
    path = tmp_path / "worker"
    key = tmp_path / "key"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    init(path, examples=True)
    w = Workspace(path)
    spec = team_jobs.Submission(version=1, revision=w.project()["revision"], selection="booking")

    def disconnect():
        raise OSError("claim unconfirmed")

    try:
        monkeypatch.setattr(w, "schedule", lambda *a: pytest.fail("dispatch before durable claim"))
        with pytest.raises(ValueError, match="explicit worker target"):
            asyncio.run(team_jobs.execute(w, "team/key", spec, "", False, disconnect))
        with pytest.raises(OSError, match="unconfirmed"):
            asyncio.run(team_jobs.execute(w, "team/key", spec, "demo", False, disconnect))
    finally:
        w.resources.close()

    w = Workspace(path)
    try:
        monkeypatch.setattr(w, "launch", lambda *a, **kw: pytest.fail("worker redialed"))
        with pytest.raises(ValueError, match="No saved launch"):
            asyncio.run(team_jobs.execute(w, "team/wrong", spec, "demo", True, lambda: None))
        for recover in (True, False):
            summary = asyncio.run(
                team_jobs.execute(w, "team/key", spec, "demo", recover, lambda: None)
            )
            assert [(r.execution, r.verdict) for r in summary.results] == [
                ("error", "inconclusive")
            ] * 2
    finally:
        w.resources.close()


def test_recovery_keeps_first_verdict_after_rejudge(tmp_path, monkeypatch):
    key = tmp_path / "secret"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "workspace"
    init(path, examples=True)
    w = Workspace(path)
    spec = team_jobs.Submission(version=1, revision=w.project()["revision"], selection="confirm")

    async def run():
        first = await team_jobs.execute(w, "team/key", spec, "demo-fixed", False, lambda: None)
        assert first.results[0].verdict == "pass"
        (id,) = w.db.execute("SELECT id FROM runs").fetchone()
        w.path.write_text(w.path.read_text().replace("Thursday at 10", "never matches"))
        w.rejudge(id)
        await w.jobs[id]
        assert w.get(id)["verdict"] == "fail"
        assert (
            await team_jobs.execute(w, "team/key", spec, "demo-fixed", True, lambda: None) == first
        )

    try:
        asyncio.run(run())
    finally:
        w.resources.close()


def test_worker_schedule_rejects_ambiguous_or_expired_approval(tmp_path, monkeypatch):
    from agent_studio import team_schedule

    for value in (
        "2030-01-01T09:00",
        "2030-01-01T09:00:00+04:65",
        "2030-01-01T09:00:00+01:00:00.5",
    ):
        with pytest.raises(ValueError, match="UTC offset"):
            team_schedule.timestamp(value)
    with pytest.raises(ValueError, match="whole seconds"):
        team_schedule.timestamp("2030-01-01T09:00:00.25Z")
    key = tmp_path / "secret"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "workspace"
    init(path)
    w = Workspace(path)
    try:
        spec = team_jobs.Submission(
            version=1, revision=w.project()["revision"], selection="confirm"
        )
        args = (w, uuid4(), ("north", "demo", "dev"), spec, "demo")
        with pytest.raises(ValueError, match="future start"):
            team_schedule.schedule(*args, 0, 1)
        team_schedule.schedule(*args, 4000000000, 4000000100)
        with w.db:
            w.db.execute("UPDATE team_schedule SET due=0,deadline=1")
    finally:
        w.resources.close()
    monkeypatch.setattr(
        team_jobs, "process", lambda *a, **kw: pytest.fail("expired job dispatched")
    )
    with pytest.raises(ValueError, match="Expired approval"):
        team_schedule.execute("dispatch", path)
    team_schedule.execute("dispatch", path)


def test_deadline_before_staging_and_during_claim_commit(tmp_path, monkeypatch):
    from types import SimpleNamespace

    key = tmp_path / "secret"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "workspace"
    init(path, examples=True)
    w = Workspace(path)
    try:
        spec = team_jobs.Submission(
            version=1, revision=w.project()["revision"], selection="confirm"
        )
        args = (w, "team/key", spec, "demo-fixed")
        monkeypatch.setattr(w, "schedule", lambda *a: pytest.fail("late dispatch"))
        clock = SimpleNamespace(time=lambda: 101)
        monkeypatch.setattr(team_jobs, "time", clock)
        commits = []

        def slow_commit():
            commits.append(True)
            clock.time = lambda: 101

        with pytest.raises(ValueError, match="approved window"):
            asyncio.run(team_jobs.execute(*args, False, slow_commit, (90, 100)))
        assert not commits and not w.db.execute("SELECT * FROM requests").fetchall()
        clock.time = lambda: 99
        with pytest.raises(ValueError, match="approved window"):
            asyncio.run(team_jobs.execute(*args, False, slow_commit, (90, 100)))
        assert commits == [True]
        summary = asyncio.run(team_jobs.execute(*args, True, lambda: None))
        assert summary.results[0].execution == "error"
        assert summary.results[0].verdict == "inconclusive"
    finally:
        w.resources.close()
