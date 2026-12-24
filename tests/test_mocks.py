from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from agent_studio.api import create_app
from agent_studio.schema import Scenario
from agent_studio.sdk import Adapter, Event
from agent_studio.workspace import Workspace, init


@pytest.mark.parametrize(
    "mocks",
    [
        None,
        {},
        {"save": "no"},
        {"save": {"x": float("inf")}},
        {"save": {"nested": [{"id": 9007199254740993}]}},
        {"save": {"nested": [-9007199254740992]}},
        {"tool": {"long": "x" * 64001}},
        {"bad tool": {}},
    ],
)
def test_invalid_mock_responses(mocks):
    with pytest.raises(ValueError):
        Scenario(id="a", name="Test", target="demo", turns=["test"], checks=[], mocks=mocks)


def test_reject_entire_suite_and_stale_revision(tmp_path):
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        project = client.get("/api/project").json()
        assert project["targets"]["demo"]["mock_tools"] == ["reschedule"]
        definition = project["definition"]
        definition["scenarios"][1]["mocks"] = {"other": {}}
        saved = client.put(
            "/api/project", json={"revision": project["revision"], "definition": definition}
        )
        assert saved.status_code == 200
        result = client.post("/api/runs", json={"selection": "booking"})
        assert result.status_code == 422 and "reschedule" in result.text
        result = client.post(
            "/api/runs", json={"selection": "reschedule", "revision": project["revision"]}
        )
        assert result.status_code == 422 and "project changed" in result.text
        assert client.get("/api/runs").json() == []


async def test_only_mock_factory_used_and_each_attempt_is_isolated(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    live = Mock(side_effect=AssertionError("Live factory called"))
    received = []

    class Local:
        def __init__(self, mocks):
            self.response = mocks["lookup"]

        async def start(self):
            pass

        async def turn(self, text):
            received.append(self.response["days"].pop())
            yield Event(kind="tool", name="lookup")
            yield Event(kind="result", name="lookup", data={"day": received[-1]})
            yield Event(kind="agent", text=received[-1])

        async def close(self):
            pass

    try:
        w.registry["local"] = Adapter(
            live, "1", tools_visible=True, mock_tools=("lookup",), mock_factory=Local
        )
        w.registry["deployed"] = Adapter(live, "1")
        project = w.project()
        definition = project["definition"]
        scenario = definition["scenarios"][1]
        scenario.update(
            target="local",
            mocks={"lookup": {"days": ["Friday"], "empty": None, "saved": False}},
            repeats=2,
            checks=[
                {
                    "name": "Day",
                    "kind": "result",
                    "tool": "lookup",
                    "field": "day",
                    "expect": "Friday",
                }
            ],
        )
        first = w.save(project["revision"], None, definition)
        with pytest.raises(ValueError, match="does not support"):
            w.launch("confirm", "", "deployed", False, None)
        assert not w.jobs
        (id,) = w.launch("confirm", "", None, False, None, revision=first["revision"])
        await w.jobs[id]
        run = w.get(id)
        assert run["verdict"] == "pass" and run["tool_policy"] == "mock"
        assert received == ["Friday", "Friday"]
        assert run["scenario"]["mocks"] == scenario["mocks"]
        assert "empty" in run["scenario"]["mocks"]["lookup"]
        scenario["mocks"]["lookup"]["saved"] = 0
        second = w.save(first["revision"], None, definition)
        (changed,) = w.launch("confirm", "", None, False, None)
        await w.jobs[changed]
        assert not w.compare(changed, id)["same_tools"]
        scenario["mocks"]["lookup"]["days"] = ["Sunday"]
        w.save(second["revision"], None, definition)
        (next_id,) = w.launch("confirm", "", None, False, None)
        await w.jobs[next_id]
        assert not w.compare(next_id, id)["same_tools"]
        assert w.get(next_id)["verdict"] == "fail"
        live.assert_not_called()
    finally:
        await w.stop()


async def test_queued_mock_cannot_fall_back_to_live(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        project = w.project()
        definition = project["definition"]
        definition["scenarios"][0]["mocks"] = {"reschedule": {"saved": False}}
        w.save(project["revision"], None, definition)
        (id,) = w.launch("reschedule", "", None, False, None)
        live = Mock()
        w.registry["demo"] = Adapter(live, "2")
        await w.jobs[id]
        assert w.get(id)["execution"] == "error"
        live.assert_not_called()
    finally:
        await w.stop()


def test_mock_integer_limits_in_yaml_and_api(tmp_path):
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        project = client.get("/api/project").json()
        source = (
            project["source"] + "\n    mocks:\n      reschedule:\n        id: [9007199254740993]\n"
        )
        payload = {"revision": project["revision"], "source": source}
        response = client.put("/api/project", json=payload)
        assert response.status_code == 422 and "safe integer" in response.text
        assert client.get("/api/project").json()["source"] == project["source"]
        payload["source"] = source.replace(
            "9007199254740993", '"9007199254740993", 9007199254740991, -9007199254740991'
        )
        assert client.put("/api/project", json=payload).is_success
        value = client.get("/api/project").json()["definition"]["scenarios"][1]["mocks"]
        assert value["reschedule"]["id"] == [
            "9007199254740993",
            9007199254740991,
            -9007199254740991,
        ]


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"day": "Monday", "time": "11:00"}, "Monday at 11:00"),
        ({}, "Friday at 10 AM"),
        ({"time": None}, "couldn't confirm"),
    ],
)
async def test_demo_confirms_the_saved_slot(fields, message):
    from agent_studio.adapters import Demo

    saved = {"saved": True, **fields}
    bot = Demo(fixed=True, mocks={"reschedule": saved})
    request, result, reply = [e async for e in bot.turn("Friday please")]
    assert request.data == {"day": "Friday", "time": "10:00"}
    assert result.data == saved
    assert message in reply.text


async def test_decision_prefix_grades_only_the_candidate_tool_calls(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        p = w.project()
        spec = {
            "id": "one-decision",
            "name": "Confirm Friday",
            "target": "demo-fixed",
            "decision_prefix": [
                {"role": "caller", "text": "Friday please."},
                {"role": "agent", "text": "Should I confirm Friday?"},
            ],
            "turns": ["Yes please."],
            "mocks": {"reschedule": {"saved": True, "day": "Friday"}},
            "checks": [
                {
                    "name": "Correct day",
                    "kind": "argument",
                    "tool": "reschedule",
                    "field": "day",
                    "expect": "Friday",
                },
                {
                    "name": "Do not cancel",
                    "kind": "forbidden_tool",
                    "tool": "cancel",
                    "expect": "absent",
                },
            ],
        }
        p["definition"]["scenarios"].append(spec)
        current = w.save(p["revision"], None, p["definition"])
        assert current["targets"]["demo-fixed"]["decision_prefix"]
        w.registry["other"] = Adapter(
            lambda: pytest.fail("Unsupported target was dispatched"),
            "fixture",
            decision_prefix=True,
        )
        assert "decision_prefix" not in w.project()["targets"]["other"]
        for target, manual in [("other", False), ("demo-fixed", True)]:
            with pytest.raises(ValueError, match="scripted text target"):
                w.launch(spec["id"], "", target, manual, None)
        assert not w.jobs
        (id,) = w.launch(spec["id"], "", None, False, None)
        await w.jobs[id]
        run = w.get(id)
        assert run["execution"] == "completed" and run["verdict"] == "pass"
        assert run["scenario"]["decision_prefix"] == spec["decision_prefix"]
        events = run["attempts"][0]["events"]
        assert [(e["kind"], e["turn"]) for e in events] == [
            ("caller", 1),
            ("tool", 1),
            ("result", 1),
            ("agent", 1),
        ]
        assert events[0]["text"] == "Yes please."
        assert events[1]["data"]["day"] == "Friday"
        outcomes = run["grades"][0]["attempts"][0]["checks"]
        assert [(c["outcome"], c["evidence"]) for c in outcomes] == [
            ("pass", [events[1]["id"]]),
            ("pass", [events[3]["id"]]),
        ]

        spec["checks"][1]["tool"] = "reschedule"
        w.save(current["revision"], None, p["definition"])
        w.rejudge(id)
        await w.jobs[id]
        updated = w.get(id)
        assert updated["verdict"] == "fail"
        assert updated["attempts"] == run["attempts"]
        assert updated["grades"][1]["attempts"][0]["checks"][1]["evidence"] == [events[1]["id"]]
    finally:
        await w.stop()


async def test_decision_mock_receives_a_fresh_prefix_and_requires_a_method(tmp_path):
    seen = []

    class Basic:
        async def start(self):
            seen.append("start")

        async def close(self):
            seen.append("close")

    class Probe(Basic):
        async def decide(self, prefix, text):
            seen.append(prefix[0].text)
            prefix[0].text = "changed"
            prefix.pop()
            yield Event(kind="agent", text=text)

    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        for name, factory in (("probe", Probe), ("invalid", Basic)):
            w.registry[name] = Adapter(
                factory,
                "1",
                tools_visible=True,
                tool_policy="mock",
                mock_tools=("reschedule",),
                mock_factory=lambda _, factory=factory: factory(),
                decision_prefix=True,
            )
        p = w.project()
        spec = p["definition"]["scenarios"][0]
        spec.update(
            target="probe",
            turns=["Candidate"],
            repeats=2,
            decision_prefix=[
                {"role": "caller", "text": "Original"},
                {"role": "agent", "text": "Confirm?"},
            ],
            mocks={"reschedule": {}},
        )
        w.save(p["revision"], None, p["definition"])
        (id,) = w.launch(spec["id"], "", None, False, None)
        await w.jobs[id]
        assert seen == ["start", "Original", "close"] * 2
        assert w.get(id)["scenario"]["decision_prefix"] == spec["decision_prefix"]
        (id,) = w.launch(spec["id"], "", "invalid", False, None)
        await w.jobs[id]
        assert seen == ["start", "Original", "close"] * 2 + ["close"]
        assert w.get(id)["execution"] == "error"
    finally:
        await w.stop()
