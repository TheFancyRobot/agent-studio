import json

from fastapi.testclient import TestClient

from agent_studio.api import create_app
from agent_studio.traces import read_trace, redacted_report
from agent_studio.workspace import init


def test_trace_preview_is_private_bounded_idempotent_and_local(tmp_path):
    init(tmp_path, examples=True)
    ready = {
        "version": 1,
        "scope": "workspace",
        "trace": "a" * 32,
        "events": [
            {"id": 2, "turn": 1, "kind": "caller"},
            {"id": 4, "parent": 2, "turn": 1, "kind": "agent"},
        ],
    }
    route = "/api/trace-files"
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        assert client.get(route + "/" + ready["trace"]).status_code == 422
        for data in [
            {**ready, "version": 2},
            {**ready, "version": True},
            {**ready, "version": 1.0},
            {**ready, "scope": "another-workspace"},
            {**ready, "events": [{"id": 1, "parent": 2, "turn": 1, "kind": "agent"}]},
            {**ready, "events": [{**ready["events"][0], "text": "private-data"}]},
        ]:
            denied = client.post(route + "/preview", json=data)
            assert denied.status_code == 422 and "private-data" not in denied.text
        headers = {"Content-Type": "application/json"}
        duplicate = json.dumps(ready).replace('"version": 1', '"version": 2, "version": 1')
        assert (
            client.post(route + "/preview", content=duplicate, headers=headers).status_code == 422
        )
        oversized = client.post(route + "/preview", content=b" " * 65537, headers=headers)
        assert oversized.status_code == 413
        preview = client.post(route + "/preview", json=ready).json()
        assert not preview["duplicate"]
        assert client.get(route + "/" + ready["trace"]).status_code == 422
        revision = {"revision": preview["revision"]}
        changed = {**ready, "events": ready["events"][:1]}
        assert client.put(route, params=revision, json=changed).status_code == 422
        saved = client.put(route, params=revision, json=ready).json()
        duplicate = client.put(route, params=revision, json=ready).json()
        assert not saved["duplicate"] and duplicate["duplicate"]
        assert client.post(route + "/preview", json=changed).status_code == 422
        assert client.get(route + "/" + ready["trace"]).json() == preview["file"]
        assert client.get("/api/runs").json() == []
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        assert client.get(route + "/" + ready["trace"]).json() == preview["file"]


def test_export_round_trips_an_interrupted_attempt_at_the_event_limit():
    events = [{"id": 1, "turn": 1, "kind": "caller"}]
    events.extend({"id": i, "turn": 1, "kind": "agent"} for i in range(2, 501))
    events.extend(
        [
            {"id": 501, "turn": 2, "kind": "caller"},
            {"id": 502, "turn": 3, "kind": "caller"},
        ]
    )
    report = redacted_report(
        {"id": "r" * 32, "busy": False, "attempts": [{"events": events}]},
        1,
    )
    payload = json.dumps(report)
    assert len(payload.encode()) <= 65536
    assert read_trace(payload).model_dump() == report
    assert report["events"][-2:] == [dict(event, parent=None) for event in events[-2:]]
