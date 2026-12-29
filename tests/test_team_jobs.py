import asyncio
import json
import os
import sys
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agent_studio import checkouts, storage, team, team_jobs
from agent_studio.cases import DatasetCommit, DatasetImport, PlanSelection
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


@pytest.mark.parametrize("split", [False, True])
def test_recovery_keeps_first_verdict_after_rejudge(tmp_path, monkeypatch, split):
    key = tmp_path / "secret"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "workspace"
    if split:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "state"))
        checkouts.initialize(path)
    init(path, examples=True, split=split)
    w = Workspace(path)
    spec = team_jobs.Submission(version=1, revision=w.project()["revision"], selection="confirm")

    async def run():
        first = await team_jobs.execute(w, "team/key", spec, "demo-fixed", False, lambda: None)
        assert first.results[0].verdict == "pass"
        (id,) = w.db.execute("SELECT id FROM runs").fetchone()
        file = path / "studio/scenarios/confirm.yaml" if split else w.path
        file.write_text(file.read_text().replace("Thursday at 10", "never matches"))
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


def test_worker_missing_team_extra_names_the_command(monkeypatch):
    monkeypatch.setitem(sys.modules, "psycopg", None)
    with pytest.raises(ValueError, match="team extra.*team scheduled"):
        team.execute("scheduled")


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


def test_worker_retention_protects_whole_launch_and_keeps_retry_ids(tmp_path, monkeypatch):
    from agent_studio import team_schedule

    key = tmp_path / "secret"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "worker"
    init(path, examples=True)
    w = Workspace(path)
    try:
        spec = team_jobs.Submission(
            version=1, revision=w.project()["revision"], selection="booking"
        )
        args = (w, "team/one", spec, "demo-fixed")
        asyncio.run(team_jobs.execute(*args, False, lambda: None))
        first, second = ids = w.launch_ids("team/one")
        team_schedule.prepare(w)
        with w.db:
            w.db.execute("INSERT INTO team_expiry VALUES ('team/one', 1)")
        w.pin(first)
        held = {"eligible": 0, "removed": 0, "held": 1}
        assert team_schedule.prune(w, True) == held
        assert w.get(second)["verdict"] == "pass"
        assert team_schedule.prune(w, False)["held"] == 0
        with w.db:
            w.db.execute("UPDATE team_expiry SET expires=1")
            w.db.execute("DELETE FROM pins")
            w.db.execute(
                "INSERT INTO case_sources VALUES ('fictional', 'one', ?, NULL)",
                ('{"a":{"run":"' + second + '"}}',),
            )
        assert team_schedule.prune(w, True) == held
        with w.db:
            w.db.execute("UPDATE team_expiry SET expires=1")
            w.db.execute("DELETE FROM case_sources")
        assert team_schedule.prune(w, False) == {"eligible": 1, "removed": 0, "held": 0}
        assert w.get(first)["actor"] == "team"
        assert team_schedule.prune(w, True) == {"eligible": 1, "removed": 1, "held": 0}
        assert w.launch_ids("team/one") == ids
        assert not w.db.execute("SELECT id FROM runs").fetchall()
        monkeypatch.setattr(w, "launch", lambda *a, **kw: pytest.fail("worker redialed"))
        for recover in (True, False):
            with pytest.raises(ValueError, match="Local worker evidence unavailable"):
                asyncio.run(team_jobs.execute(*args, recover, lambda: None))
    finally:
        w.resources.close()


def test_worker_retention_limits_the_batch_and_rechecks_held_launches(tmp_path, monkeypatch):
    from agent_studio import team_schedule

    key = tmp_path / "secret"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "worker"
    init(path, examples=True)
    w = Workspace(path)
    try:
        team_schedule.prepare(w)
        edits = [
            {"busy": True},
            {"record": True},
            {"actor": "api"},
            {"triage": [{}]},
            {"grades": [{}, {}]},
        ]
        with w.db:
            for i in range(12):
                run_id = uuid4().hex
                ids = [run_id]
                receipt = f"team/{i:02}"
                run = {
                    "actor": "team",
                    "original_graded": True,
                    "busy": False,
                    "record": False,
                    "launch": {"ids": ids},
                    "grades": [{}],
                }
                if i < len(edits):
                    run.update(edits[i])
                w.db.execute("INSERT INTO runs VALUES (?,?)", (run_id, json.dumps(run)))
                w.db.execute(
                    "INSERT INTO requests VALUES (?,?,?)", (receipt, "fixture", json.dumps(ids))
                )
                w.db.execute("INSERT INTO team_expiry VALUES (?,1)", (receipt,))
        assert team_schedule.prune(w, True) == {"eligible": 5, "removed": 5, "held": 5}
        assert team_schedule.prune(w, True) == {"eligible": 2, "removed": 2, "held": 0}
        assert w.db.execute("SELECT count(*) FROM runs").fetchone() == (5,)
        with w.db:
            w.db.execute("UPDATE team_expiry SET expires=1")
        assert team_schedule.prune(w, False)["held"] == 5
    finally:
        w.resources.close()


async def test_first_grade_after_interruption_is_a_regrade_for_retention(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from agent_studio import team_schedule

    key = tmp_path / "key"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "worker"
    init(path, examples=True)
    w = Workspace(path)
    try:
        spec = team_jobs.Submission(
            version=1, revision=w.project()["revision"], selection="confirm"
        )
        with monkeypatch.context() as patch:
            patch.setattr(w, "grade", AsyncMock(side_effect=asyncio.CancelledError))
            await team_jobs.execute(w, "team/retry", spec, "demo-fixed", False, lambda: None)
        (run_id,) = w.launch_ids("team/retry")
        assert not w.get(run_id)["original_graded"]
        team_schedule.prepare(w)
        with w.db:
            w.db.execute("INSERT INTO team_expiry VALUES ('team/retry',1)")
        w.rejudge(run_id)
        await w.jobs[run_id]
        assert team_schedule.prune(w, True)["held"] == 1
        assert w.get(run_id)["verdict"] == "pass"
    finally:
        await w.stop()


def test_worker_trace_uses_one_original_attempt_from_the_published_launch(tmp_path, monkeypatch):
    key = tmp_path / "secret"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "worker"
    init(path, examples=True)
    w = Workspace(path)
    try:
        scope, job = ("north", "demo", "dev"), uuid4()
        spec = team_jobs.Submission(
            version=2, revision=w.project()["revision"], selection="booking"
        )
        launch = team_jobs.launch_key(scope, job, spec.version, spec.revision)
        summary = asyncio.run(team_jobs.execute(w, launch, spec, "demo-fixed", False, lambda: None))
        first, second = w.launch_ids(launch)
        monkeypatch.setattr(w, "launch", lambda *a, **kw: pytest.fail("trace dispatched"))
        read = team_jobs.worker_trace
        trace = read(w, scope, job, 2, summary, "confirm", 1)
        assert trace.file.model_dump() == w.trace_report(second, 1)
        assert trace.file.model_dump() != w.trace_report(first, 1)
        assert second not in trace.model_dump_json()
        with pytest.raises(ValueError):
            read(w, scope, job, 2, summary, "confirm", 2)
        with pytest.raises(ValueError):
            read(w, scope, job, 1, summary, "confirm", 1)
        with pytest.raises(ValueError):
            read(w, ("north", "demo", "prod"), job, 2, summary, "confirm", 1)
        for change in ({"target": "other"}, {"results": summary.results[::-1]}):
            with pytest.raises(ValueError):
                read(w, scope, job, 2, summary.model_copy(update=change), "confirm", 1)
    finally:
        w.resources.close()


def test_worker_cases_pin_the_private_plan_through_claim_and_recovery(tmp_path, monkeypatch):
    key = tmp_path / "secret"
    storage.keygen(key)
    monkeypatch.setenv("STUDIO_KEY_FILE", str(key))
    path = tmp_path / "worker"
    init(path, examples=True)
    w = Workspace(path)
    try:
        w.path.write_text(
            w.path.read_text()
            .replace("id: reschedule", "id: reschedule\n    repeats: 2")
            .replace("Friday morning", "On {{input.day}} morning")
            .replace("expect: Friday", "expect: '{{expect.day}}'")
        )
        name = "private-bookings"
        body = DatasetImport(
            format="csv",
            source="id,input.day,expect.day\nprivate-a,Friday,Friday\nprivate-b,Friday,Thursday",
        )
        revision = w.datasets.preview(name, body)["revision"]
        w.datasets.commit(name, DatasetCommit(**body.model_dump(), revision=revision))
        scope, job = ("north", "demo", "dev"), uuid4()
        spec = team_jobs.Submission(
            version=1, revision=w.project()["revision"], selection="reschedule"
        )
        launch = team_jobs.launch_key(scope, job, spec.version, spec.revision)
        plan = PlanSelection(
            selection=spec.selection,
            targets=["demo-fixed"],
            dataset=name,
            dataset_revision=revision,
        )
        args = (w, launch, spec, "demo-fixed")

        def check_claim():
            assert len(w.launch_ids(launch)) == 2
            assert not w.jobs

        with pytest.raises(ValueError, match="dataset revision"):
            invalid = plan.model_copy(update={"dataset_revision": "0" * 64})
            asyncio.run(team_jobs.execute(*args, False, pytest.fail, plan=invalid))
        with pytest.raises(ValueError, match="project changed"):
            stale = spec.model_copy(update={"revision": "0" * 64})
            asyncio.run(
                team_jobs.execute(w, launch, stale, "demo-fixed", False, pytest.fail, plan=plan)
            )
        assert not w.launch_ids(launch)
        preview = w.plan_preview(plan, worker_revision=spec.revision)
        assert preview["planned"] == 4
        assert w.plan_preview(plan)["planned"] == 2
        summary = asyncio.run(team_jobs.execute(*args, False, check_claim, plan=plan))
        assert [(r.scenario, r.verdict) for r in summary.results] == [
            ("case-row-1", "pass"),
            ("case-row-2", "fail"),
        ]
        first, second = ids = w.launch_ids(launch)
        assert [len(w.get(i)["attempts"]) for i in ids] == [2, 2]
        assert w.get(first)["case"]["revision"] == revision
        assert w.get(second)["case"]["id"] == "private-b"
        assert w.get(second)["launch"]["ids"] == ids
        trace = team_jobs.worker_trace(w, scope, job, 1, summary, "case-row-2", 2)
        assert trace.file.model_dump() == w.trace_report(second, 2)
        for private in ("private", "Friday", "Thursday", revision, first, second):
            assert private not in summary.model_dump_json() + trace.model_dump_json()
        with pytest.raises(ValueError, match="published result"):
            team_jobs.worker_trace(w, scope, job, 1, summary, "private-b", 1)
        with pytest.raises(ValueError, match="published result"):
            team_jobs.worker_trace(
                w,
                scope,
                job,
                1,
                summary.model_copy(update={"results": summary.results[::-1]}),
                "case-row-2",
                1,
            )
        monkeypatch.setattr(w, "schedule", lambda *a: pytest.fail("unexpected dispatch"))

        def lost_ack():
            raise OSError("claim unconfirmed")

        pending = (w, team_jobs.launch_key(scope, uuid4(), 1, spec.revision), spec, "demo-fixed")
        with pytest.raises(OSError, match="claim unconfirmed"):
            asyncio.run(team_jobs.execute(*pending, False, lost_ack, plan=plan))
        staged = w.launch_ids(pending[1])
        assert len(staged) == 2 and not any(w.get(i)["attempts"] for i in staged)
        recovered = asyncio.run(team_jobs.execute(*pending, True, pytest.fail, plan=plan))
        assert [(r.execution, r.verdict) for r in recovered.results] == [
            ("error", "inconclusive")
        ] * 2
        assert w.launch_ids(pending[1]) == staged

        w.path.write_text(w.path.read_text() + "\n")
        for changed in (None, invalid, plan.model_copy(update={"dataset": "other"})):
            with pytest.raises(ValueError):
                asyncio.run(team_jobs.execute(*args, True, pytest.fail, plan=changed))
        assert asyncio.run(team_jobs.execute(*args, True, pytest.fail, plan=plan)) == summary
        assert w.launch_ids(launch) == ids
    finally:
        w.resources.close()


def test_worker_external_cases_confirm_before_claim_and_stop_on_failure(
    tmp_path, monkeypatch, capsys
):
    from unittest.mock import MagicMock

    import httpx

    pytest.importorskip("psycopg")
    monkeypatch.setenv("STUDIO_RETELL_KEY", "private-key")
    monkeypatch.setenv("STUDIO_RETELL_AGENT_ID", "desk")
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        w.path.write_text(
            w.path.read_text()
            .replace("id: confirm", "id: confirm\n    repeats: 2")
            .replace("When is my next appointment?", "Is {{input.day}} available?")
        )
        missing = DatasetImport(format="csv", source="id\nprivate-missing")
        invalid = w.datasets.preview("incomplete", missing)["revision"]
        w.datasets.commit("incomplete", DatasetCommit(**missing.model_dump(), revision=invalid))
        body = DatasetImport(
            format="csv", source="id,input.day\nprivate-a,Friday\nprivate-b,Monday"
        )
        revision = w.datasets.preview("bookings", body)["revision"]
        w.datasets.commit("bookings", DatasetCommit(**body.model_dump(), revision=revision))
        scope, job = ("north", "desk", "dev"), uuid4()
        spec = team_jobs.Submission(
            selection="confirm", version=1, revision=w.project()["revision"]
        )
        key = team_jobs.launch_key(scope, job, 1, spec.revision)
        cipher = AESGCM(os.urandom(32))
        row = (*scope, 1, team_jobs.seal(cipher, scope, job, 1, spec), True)
        db = MagicMock()
        db.__enter__.return_value = db
        monkeypatch.setattr(team_jobs, "connect", lambda service: db)
        monkeypatch.setattr(team_jobs.team_projects, "project_cipher", lambda: cipher)
        replies = db.execute.return_value.fetchone
        options = {"dataset": "bookings", "dataset_revision": revision}
        args = (w, job, *scope, "confirm", "retell")
        calls = []

        async def respond(self, request):
            assert w.launch_ids(key) and db.commit.called
            calls.append(request.url.path)
            if calls[-1] == "/create-chat":
                return httpx.Response(201, json={"chat_id": "private-chat"})
            if calls[-1] == "/create-chat-completion":
                return httpx.Response(
                    200, json={"messages": [{"role": "agent", "content": "Thursday"}]}
                )
            assert calls[-1] == "/end-chat/private-chat"
            return httpx.Response(202)

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
        with pytest.raises(ValueError, match="schedule"):
            team_jobs.process(*args, False, **options, at=1, until=2)
        replies.return_value = row
        with pytest.raises(ValueError, match="terminal"):
            team_jobs.process(*args, False, **options)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
        with pytest.raises(ValueError, match="terminal"):
            team_jobs.process(*args, False, dataset="incomplete", dataset_revision=invalid)
        assert "private-" not in capsys.readouterr().err
        monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
        with pytest.raises(ValueError, match="private-missing is missing"):
            team_jobs.process(*args, False, dataset="incomplete", dataset_revision=invalid)
        monkeypatch.setattr("builtins.input", lambda: "start 2")
        with pytest.raises(ValueError, match="confirmed"):
            team_jobs.process(*args, False, **options)
        prompt = capsys.readouterr()
        assert not prompt.out and "private-a" in prompt.err and "start 4" in prompt.err
        assert "private-key" not in prompt.err and "retell" in prompt.err

        def approve():
            assert db.rollback.called and not w.launch_ids(key) and not calls
            return "start 4"

        monkeypatch.setattr("builtins.input", approve)
        replies.side_effect = [row, None]
        with pytest.raises(ValueError, match="eligible"):
            team_jobs.process(*args, False, **options)
        replies.side_effect = [row, (*row[:-1], False)]
        with pytest.raises(ValueError, match="changed"):
            team_jobs.process(*args, False, **options)

        def approve_stale():
            w.account_edits += 1
            return approve()

        replies.side_effect = [row, row]
        monkeypatch.setattr("builtins.input", approve_stale)
        with pytest.raises(ValueError, match="current worker case plan"):
            team_jobs.process(*args, False, **options)
        monkeypatch.setattr("builtins.input", approve)
        db.reset_mock()
        replies.side_effect = [row, row, (True,)]
        team_jobs.process(*args, False, **options)
        saved = capsys.readouterr().out
        assert "private" not in saved and revision not in saved
        results = json.loads(saved)["summary"]["results"]
        assert [r["execution"] for r in results] == ["error", "cancelled"]
        assert calls == ["/create-chat", "/create-chat-completion", "/end-chat/private-chat"]
        assert len(w.launch_ids(key)) == 2
        monkeypatch.setattr("builtins.input", lambda: pytest.fail("prompt on recovery"))
        replies.side_effect = [row, (True,)]
        team_jobs.process(*args, True, **options)
        assert capsys.readouterr().out == saved and len(calls) == 3
    finally:
        w.resources.close()
