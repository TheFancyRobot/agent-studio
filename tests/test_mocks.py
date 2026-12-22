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
