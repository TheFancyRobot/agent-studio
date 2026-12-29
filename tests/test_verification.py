import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from agent_studio import checkouts, cli
from agent_studio.api import create_app
from agent_studio.verification import github_link, outcome, report
from agent_studio.workspace import Workspace, init


@pytest.mark.parametrize(
    ("execution", "verdict", "expected"),
    [
        ("completed", "pass", "passed"),
        ("completed", "fail", "failed"),
        ("cancelled", "fail", "failed"),
        ("error", "pass", "incomplete"),
        ("completed", "unjudged", "incomplete"),
        ("completed", "inconclusive", "incomplete"),
        ("cancelled", "pass", "incomplete"),
    ],
)
def test_outcome(execution, verdict, expected):
    assert outcome({"execution": execution, "verdict": verdict}) == expected


@pytest.mark.parametrize(
    ("results", "policy", "decision", "code"),
    [
        (["passed", "incomplete"], "block", "block", 2),
        (["incomplete"], "warn", "warn", 0),
        (["incomplete", "failed"], "warn", "block", 1),
        (["passed"], "block", "pass", 0),
    ],
)
def test_gate_cli_returns_counts_only(monkeypatch, capsys, results, policy, decision, code):
    final = report(results, policy)
    assert final["decision"] == decision
    pending = report([None], policy)
    responses = iter([{"ids": ["a" * 32]}, pending, final])

    def call(method, path, **body):
        if method == "GET":
            assert path.endswith("/verification")
        return next(responses)

    monkeypatch.setattr(cli, "call", call)
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(
        "sys.argv", ["agent-studio", "run", "secret", "--change", "private", "--gate"]
    )
    assert cli.main() == code
    captured = capsys.readouterr()
    assert json.loads(captured.out) == final and not captured.err


def test_gate_cli_errors_are_private(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise cli.StudioInputError("private model and target")

    monkeypatch.setattr(cli, "call", fail)
    monkeypatch.setattr("sys.argv", ["agent-studio", "run", "secret", "--gate"])
    assert cli.main() == 2
    captured = capsys.readouterr()
    assert not captured.out and "private" not in captured.err


@pytest.mark.parametrize("option", ["--manual", "--key=test", "--wait"])
def test_gate_rejects_unsafe_options(monkeypatch, option):
    monkeypatch.setattr("sys.argv", ["agent-studio", "run", "confirm", "--gate", option])
    with pytest.raises(SystemExit, match="2"):
        cli.main()


@pytest.mark.parametrize("length,split", [(40, False), (64, False), (64, True)])
def test_actions_approval(tmp_path, monkeypatch, capsys, length, split):
    if split:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "state"))
        tmp_path = tmp_path / "checkout"
        checkouts.initialize(tmp_path)
    init(tmp_path, examples=True, split=split)
    monkeypatch.setenv("STUDIO_GATE_POLICY", '{"incomplete":"warn","suites":{"booking":"block"}}')
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY_ID", "123")
    monkeypatch.setenv("GITHUB_RUN_ID", "456")
    monkeypatch.setenv("GITHUB_SHA", "a" * length)
    monkeypatch.setattr("sys.argv", ["agent-studio", "github-check"])

    replace_recipient = False
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:

        def request(method, url, *, json, headers, **kwargs):
            path = cli.httpx.URL(url).raw_path.decode()
            if replace_recipient and method == "POST" and path == "/api/runs":
                changed = client.post(
                    "/api/integrations",
                    json={"role": "target", "provider": "ollama", "model": "after-preview"},
                )
                assert changed.is_success
            return client.request(method, path, json=json, headers=headers)

        monkeypatch.setattr(cli.httpx, "request", request)
        approval = {
            "commit": "a" * length,
            "revision": cli.project()["revision"],
            "repository_id": "123",
            "suite": "booking",
            "target": "demo-fixed",
        }

        def check(code, **changes):
            monkeypatch.setenv("STUDIO_GITHUB_APPROVAL", json.dumps({**approval, **changes}))
            assert cli.main() == code
            captured = capsys.readouterr()
            if code == 2:
                assert captured.err == "Verification unavailable. Check the local service.\n"
            else:
                assert not captured.err
            return captured.out

        for change in [
            {"commit": "b" * length},
            {"revision": "0" * 64},
            {"repository_id": "111"},
            {"suite": "confirm"},
            {"report": "private"},
            {"incomplete": "warn"},
        ]:
            assert not check(2, **change)
        assert not cli.runs()
        with monkeypatch.context() as broken:
            actual = cli.project()
            for invalid in [
                None,
                {},
                {**actual, "definition": {}},
                {**actual, "integration_revision": None},
            ]:
                broken.setattr(cli, "project", lambda invalid=invalid: invalid)
                assert not check(2)
            broken.setattr(cli, "project", lambda: actual)
            for receipt in [None, {}, {"ids": []}, {"ids": ["a" * 32]}, {"ids": ["a" * 32] * 2}]:
                broken.setattr(cli, "run", lambda *a, receipt=receipt, **kw: receipt)
                assert not check(2)
        assert not cli.runs()
        replace_recipient = True
        assert not check(2)
        assert not cli.runs()
        replace_recipient = False
        assert not check(0)
        original_ids = {r["id"] for r in cli.runs()}
        first_integration_revision = cli.project()["integration_revision"]

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        assert cli.project()["integration_revision"] != first_integration_revision
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
        assert json.loads(check(0, report="counts")) == report(["passed"] * 2, "block")
        assert not check(2, target="demo")
        assert {r["id"] for r in cli.runs()} == original_ids
        assert len(original_ids) == 2
        monkeypatch.setenv("GITHUB_RUN_ID", "457")
        assert json.loads(check(1, target="demo", report="counts")) == report(
            ["failed", "passed"], "block"
        )
        assert len(cli.runs()) == 4
        path = tmp_path / ("studio/scenarios/confirm.yaml" if split else "studio.yaml")
        path.write_text(path.read_text() + "\n# changed")
        assert not check(2, target="demo")
        assert len(cli.runs()) == 4


def test_required_policy_checked_at_dispatch_and_on_retry(tmp_path, monkeypatch):
    init(tmp_path, examples=True)
    monkeypatch.setenv("STUDIO_GATE_POLICY", '{"incomplete":"block"}')
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        info = client.get("/api/project").json()
        data = {
            "selection": "booking",
            "revision": info["revision"],
            "integration_revision": info["integration_revision"],
            "required_policy": "block",
            "key": "saved",
        }
        assert (
            client.post("/api/runs", json={**data, "integration_revision": None}).status_code == 422
        )
        ids = client.post("/api/runs", json=data).json()["ids"]
    monkeypatch.setenv("STUDIO_GATE_POLICY", '{"incomplete":"warn"}')
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        data["integration_revision"] = client.get("/api/project").json()["integration_revision"]
        for key in ["saved", "fresh"]:
            assert client.post("/api/runs", json={**data, "key": key}).status_code == 422
        assert {r["id"] for r in client.get("/api/runs").json()} == set(ids)


def test_counts_only_rejects_unknown_or_inconsistent_fields(monkeypatch, capsys):
    valid = report(["incomplete"], "warn")
    for fields in [{"extra": "sensitive"}, {"decision": "pass"}, {"incomplete": -1}]:
        monkeypatch.setattr(cli, "verification", lambda _, fields=fields: {**valid, **fields})
        with pytest.raises(ValueError):
            cli.wait_gate("test")
    assert not capsys.readouterr().out


async def test_gate_isolates_launch_and_survives_restart(tmp_path, monkeypatch):
    init(tmp_path, examples=True)
    monkeypatch.setenv("STUDIO_GATE_POLICY", '{"incomplete":"warn","suites":{"booking":"block"}}')
    w = Workspace(tmp_path)
    try:
        pair = w.launch("booking", "private", None, False, None)
        fixed = w.launch("booking", "private", "demo-fixed", False, None)
        assert w.verification(pair[0])["pending"] == 2
        await asyncio.gather(*w.jobs.values())
        original = w.verification(pair[1])
        assert original == {
            "decision": "block",
            "policy": "block",
            "passed": 1,
            "failed": 1,
            "incomplete": 0,
            "pending": 0,
        }
        assert w.verification(fixed[0])["decision"] == "pass"
        run = w.get(pair[0])
        assert run["verdict"] == "fail"
        run["verdict"] = "pass"
        w.store(run)
        assert w.verification(pair[0]) == original
        del run["launch"]
        run["id"] = "b" * 32
        w.store(run)
        with pytest.raises(ValueError, match="predates"):
            w.verification(run["id"])
    finally:
        await w.stop()
    monkeypatch.setenv("STUDIO_GATE_POLICY", '{"incomplete":"warn"}')
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        response = client.get("/api/runs/" + pair[0] + "/verification")
        assert response.json() == original


async def test_grading_interruption_does_not_turn_green_after_rejudge(tmp_path, monkeypatch):
    init(tmp_path, examples=True)
    monkeypatch.setenv("STUDIO_GATE_POLICY", '{"incomplete":"warn","suites":{"confirm":"block"}}')
    w = Workspace(tmp_path)
    try:

        async def interrupted(*args):
            raise ValueError("interrupted")

        with monkeypatch.context() as patch:
            patch.setattr("agent_studio.workspace.evaluate", interrupted)
            (id,) = w.launch("confirm", "", None, False, None)
            with pytest.raises(ValueError, match="interrupted"):
                await w.jobs[id]
        assert w.verification(id)["decision"] == "warn"
        w.rejudge(id)
        await w.jobs[id]
        assert w.get(id)["verdict"] == "pass"
        assert w.verification(id)["incomplete"] == 1
    finally:
        await w.stop()


def test_bad_operator_policy_prevents_startup(tmp_path, monkeypatch):
    init(tmp_path)
    monkeypatch.setenv("STUDIO_GATE_POLICY", '{"incomplete":"ignore"}')
    with pytest.raises(ValueError, match="STUDIO_GATE_POLICY"):
        Workspace(tmp_path)


def test_github_links_only_for_canonical_references():
    repo = "https://github.com/example/agent-studio"
    assert github_link(" example/agent-studio#17 ") == repo + "/issues/17"
    for path in ["/issues/17", "/pull/17", "/commit/" + "0" * 40, "/commit/" + "a" * 64]:
        assert github_link(repo + path) == repo + path
    for ref in [
        "#17",
        "javascript:alert(1)",
        "https://github.com.evil.test/example/a/issues/1",
        "example/..#17",
        "example/.#1",
        "example/%2f#1",
        repo + "/pull/1?private=true",
        repo + "/pull/1#comment",
        repo + "/commit/1234567",
        "https://github.com@evil.test/a/b/issues/1",
    ]:
        assert github_link(ref) is None


async def test_launch_regressions_match_scenario_and_ignore_rejudging(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        first = w.launch("booking", "private", "demo-fixed", False, None)
        other = w.launch("confirm", "private", None, False, None)
        with pytest.raises(ValueError, match="No earlier launch"):
            w.regression_report(first[1])
        spec = w.project()
        spec["definition"]["suites"]["booking"].reverse()
        w.save(spec["revision"], None, spec["definition"])
        second = w.launch("booking", "private", "demo", False, None)
        assert {row["status"] for row in w.regression_report(second[0])["rows"]} == {"pending"}
        await asyncio.gather(*w.jobs.values())
        result = w.regression_report(second[1])
        assert "private" not in json.dumps(result)
        assert result["baseline"] == first[0]
        assert result == w.regression_report(second[0], first[1])
        assert [r["status"] for r in result["rows"]] == ["unchanged", "regressed"]
        row = result["rows"][1]
        assert row["scenario"] == "reschedule"
        assert result["coverage"] == {"comparable": 2, "total": 2}
        assert row["before"] == {
            "id": first[0],
            "target": "demo-fixed",
            "outcome": "passed",
            "project_revision": spec["revision"],
            "provenance": None,
            "planned": 1,
            "attempts": ["pass"],
        }
        assert row["after"] == {
            "id": second[1],
            "target": "demo",
            "outcome": "failed",
            "project_revision": w.project()["revision"],
            "provenance": None,
            "planned": 1,
            "attempts": ["fail"],
        }
        assert row["before"]["project_revision"] != row["after"]["project_revision"]
        for baseline in [second[1], other[0]]:
            with pytest.raises(ValueError, match="different launch"):
                w.regression_report(second[0], baseline)

        updated = w.project()
        updated["definition"]["scenarios"][0]["checks"] = [
            {"name": "Accept the wrong day", "kind": "contains", "expect": "Thursday"}
        ]
        w.save(updated["revision"], None, updated["definition"])
        w.rejudge(second[1])
        await w.jobs[second[1]]
        original, revised = w.get(second[1])["grades"]
        assert (original["verdict"], revised["verdict"]) == ("fail", "pass")
        assert original["revision"] != revised["revision"]
        assert w.regression_report(second[0]) == result
        w.save(w.project()["revision"], None, spec["definition"])
        third = w.launch("booking", "", "demo-fixed", False, None)
        await asyncio.gather(*w.jobs.values())
        assert w.regression_report(third[0])["rows"][1]["status"] == "recovered"
        assert w.regression_report(third[0], first[1])["rows"][1]["status"] == "unchanged"
    finally:
        await w.stop()
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        assert client.get(f"/api/runs/{second[0]}/regressions?baseline={first[0]}").json() == result


async def test_launch_regressions_expose_coverage_and_setup_differences(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        first = w.launch("booking", "", "demo", False, None)
        project = w.project()
        project["definition"]["suites"]["booking"] = ["confirm"]
        project["definition"]["scenarios"][1]["turns"] = ["Which day?"]
        w.save(project["revision"], None, project["definition"])
        second = w.launch("booking", "", "demo", False, None)
        await asyncio.gather(*w.jobs.values())
        result = w.regression_report(second[0])
        assert result["coverage"] == {"comparable": 0, "total": 2}
        rows = result["rows"]
        assert [r["status"] for r in rows] == ["setup_changed", "removed"]
        assert rows[1]["after"] is None
        assert w.regression_report(first[0], second[0])["rows"][0]["status"] == "added"
        run = w.get(second[0])
        run["manual"] = True
        w.store(run)
        assert w.regression_report(second[0])["rows"][0]["status"] == "interactive"
        run["original_outcome"] = "incomplete"
        w.store(run)
        assert w.regression_report(second[0])["rows"][0]["status"] == "incomplete"
        run = w.get(first[0])
        run["launch"]["ids"] = [first[0]]
        w.store(run)
        with pytest.raises(ValueError, match="membership"):
            w.regression_report(second[0])
    finally:
        await w.stop()


async def test_regression_attempts_follow_original_grade_only(tmp_path):
    from agent_studio.adapters import Demo
    from agent_studio.sdk import Adapter

    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        spec = w.project()
        scenario = spec["definition"]["scenarios"][0]
        scenario.update(repeats=2, threshold=0.5)
        scenario["checks"][1]["critical"] = False
        w.save(spec["revision"], None, spec["definition"])
        sessions = iter([Demo(True), Demo(False)])
        w.registry["mixed"] = Adapter(
            lambda: next(sessions), "private", tools_visible=True, tool_policy="mock"
        )
        w.launch("reschedule", "", "demo-fixed", False, None)
        (new,) = w.launch("reschedule", "private", "mixed", False, None)
        await asyncio.gather(*w.jobs.values())
        result = w.regression_report(new)
        row = result["rows"][0]
        assert "private" not in json.dumps(result)
        assert row["status"] == "unchanged"
        assert row["before"]["attempts"] == ["pass", "pass"]
        assert row["after"]["attempts"] == ["pass", "fail"]
        assert row["after"]["outcome"] == "passed"
        run = w.get(new)
        run["original_outcome"] = "incomplete"
        for marker in (False, None):
            if marker is None:
                del run["original_graded"]
            else:
                run["original_graded"] = marker
            w.store(run)
            assert w.regression_report(new)["rows"][0]["after"]["attempts"] is None
    finally:
        await w.stop()


async def test_regressions_distinguish_effective_setup(tmp_path):
    from agent_studio.schema import digest

    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        (old,) = w.launch("reschedule", "", "demo-fixed", False, None)
        (new,) = w.launch("reschedule", "", "demo", False, None)
        await asyncio.gather(*w.jobs.values())

        def status():
            return w.regression_report(new, old)["rows"][0]["status"]

        candidate = w.get(new)
        grade = candidate["grades"][0]
        grade["policy"]["judge"] = {"model": "unused"}
        grade["revision"] = digest(grade["policy"])
        w.store(candidate)
        assert status() == "regressed"
        baseline = w.get(old)
        for run in (baseline, candidate):
            run["grades"][0]["policy"]["checks"][0]["kind"] = "judge"
            w.store(run)
        assert status() == "setup_changed"
        candidate["grades"][0]["policy"]["judge"] = None
        for run, data in [(baseline, {"x": 1, "y": 2}), (candidate, {"y": 2, "x": 1})]:
            run["grades"][0]["revision"] = digest(run["grades"][0]["policy"])
            run["scenario"]["mocks"] = {"reschedule": {"response": data}}
            w.store(run)
        assert status() == "setup_changed"
    finally:
        await w.stop()


def test_voice_timing_percentiles_exclude_missing_incompatible_and_changed_results():
    from agent_studio.verification import voice_measurements, voice_timing_comparison

    def recorded(mode, observations, target="websocket"):
        return {
            "mode": mode,
            "target": target,
            "adapter": "PCM16",
            "attempts": [
                {
                    "events": [{"id": i, "kind": "agent"} for i in range(len(observations))],
                    "voice_timing": {str(i): sample for i, sample in enumerate(observations)},
                }
            ],
        }

    def row(before, after, status="unchanged"):
        return {"status": status, "before": {"id": before}, "after": {"id": after}}

    def sample(ms, version="pcm-observed-v1"):
        return {
            "definition": version,
            "clock": "worker-monotonic",
            "recognition_ms": ms,
        }

    runs = {
        "old": recorded("audio", [sample(40), {}, sample(999, "future"), sample(90)]),
        "new": recorded("audio", [sample(25), {}, sample(80), sample(125)]),
        "changed": recorded("audio", [sample(1000)]),
        "phone": recorded("telephony", [sample(1000)]),
        "deepgram": recorded("audio", [sample(1000)], "deepgram"),
    }
    for id, fixture, seed, ms in [
        ("quiet", "quiet", 0, 55),
        ("noise", "noise", 19, 800),
        ("other-noise", "noise", 20, 900),
    ]:
        runs[id] = recorded("audio", [sample(ms)])
        runs[id]["scenario"] = {
            "acoustics": {"fixture": fixture, "version": "pcm-v1", "seed": seed}
        }
    measurements = {id: voice_measurements(run) for id, run in runs.items()}
    assert voice_measurements({"mode": "text"}) is None
    assert voice_timing_comparison([], {}) is None
    assert (
        voice_timing_comparison([row("old", "phone"), row("old", "deepgram")], measurements) == []
    )
    [audio] = voice_timing_comparison(
        [row("old", "new"), row("old", "changed", "setup_changed")],
        measurements,
    )
    assert audio["mode"] == "audio"
    assert audio["baseline"]["replies"] == audio["current"]["replies"] == 4
    assert audio["baseline"]["stages"]["recognition_ms"] == {"p50": 40, "p95": 90, "count": 2}
    assert audio["current"]["stages"]["recognition_ms"] == {"p50": 80, "p95": 125, "count": 3}
    assert audio["baseline"]["stages"]["caller_prepare_ms"] == {
        "p50": None,
        "p95": None,
        "count": 0,
    }

    cohorts = voice_timing_comparison(
        [
            row("old", "new"),
            row("quiet", "quiet"),
            row("noise", "noise"),
            row("noise", "other-noise"),
        ],
        measurements,
    )
    assert len(cohorts) == 3
    assert [c.get("acoustics", {}).get("fixture") for c in cohorts] == [None, "noise", "quiet"]
    assert [c["current"]["stages"]["recognition_ms"]["p95"] for c in cohorts] == [125, 800, 55]
