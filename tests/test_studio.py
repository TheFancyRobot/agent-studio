import asyncio
import json
import os
import time
from unittest.mock import AsyncMock

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from agent_studio.api import create_app
from agent_studio.cli import commands, mcp_server
from agent_studio.evaluation import check, evaluate, verdict
from agent_studio.providers import Hosted, hosted
from agent_studio.schema import Check, Scenario, parse
from agent_studio.workspace import Workspace, init


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in os.environ.copy():
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)


@pytest.fixture
def client(tmp_path):
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        yield client


def test_guards(client):
    assert client.get("/api/project", headers={"Host": "malicious.example"}).status_code == 400
    assert (
        client.post(
            "/api/runs", json={"selection": "confirm"}, headers={"origin": "https://other.example"}
        ).status_code
        == 403
    )
    assert (
        client.post("/api/runs", content="{}", headers={"content-type": "text/plain"}).status_code
        == 415
    )
    assert (
        client.post(
            "/api/runs", json={"selection": "confirm", "target": "https://other.example"}
        ).status_code
        == 422
    )


@pytest.mark.parametrize(
    "source",
    [
        "version: 1\nversion: 2",
        "a: &a [*a]",
        "!!python/name:os.system",
        "version: 2",
        "!!binary abc",
    ],
)
def test_bad_yaml(source):
    with pytest.raises((ValueError, yaml.YAMLError)):
        parse(source)


def test_write(client):
    p = client.get("/api/project").json()
    payload = {"revision": p["revision"], "source": p["source"] + "\n# updated"}
    assert client.put("/api/project", json=payload).status_code == 200
    assert client.put("/api/project", json=payload).status_code == 422
    assert client.get("/api/project").json()["source"] == payload["source"]


def wait(client, id):
    for _ in range(150):
        run = client.get("/api/runs/" + id).json()
        if not run["busy"]:
            return run
        time.sleep(0.03)
    pytest.fail("Run did not finish")


@pytest.mark.parametrize("length", [40, 64])
def test_launch_provenance(client, length):
    original = client.post("/api/runs", json={"selection": "booking"}).json()["ids"]
    wait(client, original[0])
    version = {"commit": "a" * length, "deployment": "test-2", "edits": "modified"}
    payload = {"selection": "booking", "key": "once", **version}
    ids = client.post("/api/runs", json=payload).json()["ids"]
    for i in ids:
        assert wait(client, i)["provenance"] == version
    same = {**payload, "commit": "A" * length}
    assert client.post("/api/runs", json=same).json()["ids"] == ids
    for changed in [{"commit": "b" * length}, {"edits": "clean"}, {"deployment": "test-3"}]:
        assert client.post("/api/runs", json={**payload, **changed}).status_code == 422
    result = client.get(f"/api/runs/{ids[0]}/regressions").json()
    for row in result["rows"]:
        assert row["before"]["provenance"] is None
        assert row["after"]["provenance"] == version
    for invalid in [{"commit": "abc"}, {"edits": "maybe"}, {"deployment": "https://private"}]:
        response = client.post("/api/runs", json={"selection": "booking", **invalid})
        assert response.status_code == 422
        assert "private" not in response.text


def test_suite_and_rejudge(client):
    payload = {"selection": "booking", "change": "PR-17", "key": "try1"}
    assert client.get("/api/launches/try1").json() == {"ids": []}
    assert client.get("/api/runs").json() == []
    ids = client.post("/api/runs", json=payload).json()["ids"]
    assert client.get("/api/launches/try1").json() == {"ids": ids}
    assert len(client.get("/api/runs").json()) == len(ids) == 2
    assert client.post("/api/runs", json=payload).json()["ids"] == ids
    assert client.post("/api/runs", json={**payload, "change": "other"}).status_code == 422
    original, control = [wait(client, i) for i in ids]
    assert original["verdict"] == "fail" and control["verdict"] == "pass"
    assert original["execution"] == "completed"
    path = "/api/runs/" + ids[0]
    assert client.post(path + "/pin", json={}).json()["grade"] == 1
    project = client.get("/api/project").json()
    definition = project["definition"]
    definition["scenarios"][0]["checks"] = definition["scenarios"][0]["checks"][:1]
    assert (
        client.put(
            "/api/project", json={"revision": project["revision"], "definition": definition}
        ).status_code
        == 200
    )
    assert client.post("/api/runs/" + ids[0] + "/rejudge", json={}).status_code == 202
    updated = wait(client, ids[0])
    assert updated["attempts"] == original["attempts"]
    assert updated["grades"][0] == original["grades"][0]
    assert updated["verdict"] == "pass"
    comparison = client.get(path + "/compare").json()
    assert comparison["before"] == "fail" and comparison["after"] == "pass"
    assert comparison["baseline_version"] == 1 and comparison["version"] == 2
    assert not comparison["same_policy"]
    assert client.get(path + "/compare?baseline=" + ids[1]).status_code == 422
    assert len(client.get("/api/runs").json()) == 2


async def test_evidence():
    assert verdict(["inconclusive", "pass", "fail"]) == "fail"
    assert verdict([]) == "unjudged"
    attempt = {
        "execution": "error",
        "events": [{"id": 1, "turn": 1, "kind": "agent", "text": "All set."}],
    }
    rule = Check(kind="tool", name="Booking", tool="book", expect="book")
    assert (await check(rule, attempt, False, None))["outcome"] == "inconclusive"
    judge = AsyncMock()
    judge.complete.return_value = '{"outcome":"pass","reason":"Fine","evidence":[999]}'
    assert (await check(Check(kind="judge", name="Safe", expect="Safe"), attempt, False, judge))[
        "outcome"
    ] == "inconclusive"
    s = Scenario(
        id="a",
        name="a",
        turns=["a"],
        target="demo",
        checks=[Check(kind="contains", name="ok", expect="all set")],
    )
    run = {"scenario": s.model_dump(), "attempts": [attempt], "tools_visible": False}
    assert (await evaluate(run, s, None))["verdict"] == "pass"
    run["scenario"]["repeats"] = 2
    run["attempts"].append(
        {"execution": "completed", "events": [{"id": 1, "turn": 1, "kind": "agent", "text": "No"}]}
    )
    s.threshold = 0.5
    assert (await evaluate(run, s, None))["verdict"] == "pass"
    s.checks[0].critical = True
    assert (await evaluate(run, s, None))["verdict"] == "fail"


@pytest.mark.parametrize("provider", ["retellai", "vapi"])
async def test_providers(provider):
    calls = []

    def handler(request):
        assert request.headers["authorization"] == "Bearer test"
        calls.append((request.url.path, json.loads(request.content or b"{}")))
        if request.url.path == "/chat":
            return httpx.Response(
                200, json={"id": "chat", "output": [{"role": "assistant", "content": "ok"}]}
            )
        return httpx.Response(
            200, json={"chat_id": "chat", "messages": [{"role": "agent", "content": "ok"}]}
        )

    a = Hosted(
        provider,
        "assistantId" if provider == "vapi" else "agent_id",
        "test",
        "test",
        httpx.MockTransport(handler),
    )
    await a.start()
    for _ in range(2):
        assert [e.text async for e in a.turn("hi")] == ["ok"]
    await a.close()
    if provider == "retellai":
        assert [p for p, _ in calls] == [
            "/create-chat",
            "/create-chat-completion",
            "/create-chat-completion",
            "/end-chat/chat",
        ]
    else:
        assert calls[-1][1]["previousChatId"] == "chat"


async def test_mcp_commands():
    assert {t.name for t in await mcp_server().list_tools()} == {c.__name__ for c in commands}


async def test_cancel(tmp_path):
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    id = studio.launch("confirm", "", None, True, None)[0]
    await asyncio.sleep(0.05)
    assert studio.get(id)["execution"] == "waiting"
    studio.jobs[id].cancel()
    await studio.jobs[id]
    assert studio.get(id)["execution"] == "cancelled"
    assert studio.get(id)["verdict"] == "inconclusive"
    await studio.stop()


@pytest.mark.parametrize(
    "args, valid",
    [
        ({"day": "Friday"}, True),
        ('{"day":"Friday"}', True),
        ('{"day":"Thursday","day":"Friday"}', False),
    ],
)
async def test_hosted_tool_calls(args, valid):
    def handler(request):
        call = {"function": {"name": "schedule", "arguments": args}}
        return httpx.Response(
            200, json={"id": "one", "output": [{"role": "assistant", "tool_calls": [call]}]}
        )

    session = Hosted("vapi", "assistantId", "example", "mock", httpx.MockTransport(handler))
    try:
        if not valid:
            with pytest.raises(ValueError, match="Duplicate field"):
                await anext(session.turn("Friday"))
            return
        events = [e async for e in session.turn("Friday")]
        assert events[0].kind == "tool" and events[0].name == "schedule"
        assert events[0].data == {"day": "Friday"}
    finally:
        await session.close()


@pytest.mark.parametrize(
    "arguments",
    [
        '{"day":"Friday"}',
        "",
        None,
        "not JSON",
        '{"day":"Thursday","day":"Friday"}',
        r'{"day":"\ud800"}',
        r'{"\ud800":"Friday"}',
    ],
)
@pytest.mark.parametrize("end_status", [204, 503])
def test_retell_chat_tool_evidence_and_cleanup(tmp_path, monkeypatch, arguments, end_status):
    monkeypatch.setenv("STUDIO_RETELL_PROFILES", "qa")
    monkeypatch.setenv("STUDIO_RETELL_QA_KEY", "retell-fixture")
    monkeypatch.setenv("STUDIO_RETELL_QA_AGENT_ID", "desk")
    steps = []

    async def respond(self, request):
        assert request.url.host == "api.retellai.com"
        steps.append((request.method, request.url.path))
        if request.url.path == "/get-chat-agent/desk":
            return httpx.Response(200, json={"agent_id": "desk"})
        if request.url.path == "/create-chat":
            return httpx.Response(201, json={"chat_id": "chat_fixture"})
        if request.url.path == "/end-chat/chat_fixture":
            return httpx.Response(end_status, text="private-error" if end_status == 503 else "")
        assert request.url.path == "/create-chat-completion"
        assert json.loads(request.content)["chat_id"] == "chat_fixture"
        if len(steps) == 3:
            messages = [{"role": "agent", "content": "Which day?"}]
        else:
            messages = [
                {
                    "role": "tool_call_invocation",
                    "name": "reschedule",
                    "arguments": arguments,
                    "tool_call_id": "private-id",
                    "thought_signature": "private-signature",
                },
                {
                    "role": "tool_call_result",
                    "tool_call_id": "private-id",
                    "content": "private-result",
                },
                {"role": "agent", "content": "Friday confirmed."},
            ]
        return httpx.Response(200, json={"messages": messages})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        body = {"target": "retell.qa", "selection": "reschedule"}
        run = wait(client, client.post("/api/runs", json=body).json()["ids"][0])
        assert steps == [
            ("GET", "/get-chat-agent/desk"),
            ("POST", "/create-chat"),
            ("POST", "/create-chat-completion"),
            ("POST", "/create-chat-completion"),
            ("PATCH", "/end-chat/chat_fixture"),
        ]
        assert "private-" not in json.dumps(run)
        warning = "Check the Retell dashboard before retrying."
        assert (warning in run.get("error", "")) == (end_status == 503)
        if end_status == 503:
            assert run["execution"] == "error" and run["original_outcome"] == "incomplete"
        if arguments == "":
            assert run["execution"] == ("completed" if end_status == 204 else "error")
            assert run["verdict"] == "inconclusive"
            tool, reply = run["attempts"][0]["events"][3:]
            assert (tool["kind"], tool["name"], tool["data"]) == ("tool", "reschedule", {})
            assert reply["text"] == "Friday confirmed."
            checks = run["grades"][0]["attempts"][0]["checks"]
            assert checks[1]["outcome"] == "inconclusive" and checks[1]["evidence"] == [4]
            assert checks[2]["outcome"] == "pass" and checks[2]["evidence"] == [5]
            return
        if arguments != '{"day":"Friday"}':
            assert run["execution"] == "error" and run["verdict"] == "inconclusive"
            if arguments == "not JSON":
                assert run["error"].startswith("JSONDecodeError")
            assert not any(e["kind"] == "tool" for e in run["attempts"][0]["events"])
            return
        assert run["verdict"] == "pass"
        tool = run["attempts"][0]["events"][3]
        assert (tool["kind"], tool["turn"], tool["name"]) == ("tool", 2, "reschedule")
        assert tool["data"] == {"day": "Friday"}
        assert run["grades"][0]["attempts"][0]["checks"][1]["evidence"] == [4]
        assert not run["tools_visible"]


@pytest.mark.parametrize("phase", ["create", "end", "invalid_id", "ambiguous_id"])
def test_retell_chat_unconfirmed_end(tmp_path, monkeypatch, phase):
    monkeypatch.setenv("STUDIO_RETELL_KEY", "private-key")
    monkeypatch.setenv("STUDIO_RETELL_AGENT_ID", "desk")
    steps = []

    async def respond(self, request):
        steps.append(request.url.path)
        if phase == "invalid_id":
            return httpx.Response(201, json={"chat_id": ".."})
        if phase == "ambiguous_id":
            return httpx.Response(201, content=b'{"chat_id":"private-A","chat_id":"private-B"}')
        if request.url.path == "/create-chat" and phase == "end":
            return httpx.Response(201, json={"chat_id": "private-chat"})
        if request.url.path == "/create-chat-completion":
            return httpx.Response(200, json={"messages": [{"role": "agent", "content": "Ok"}]})
        raise asyncio.CancelledError

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        body = {"target": "retell", "selection": "confirm"}
        run = wait(client, client.post("/api/runs", json=body).json()["ids"][0])
        assert run["execution"] == ("cancelled" if phase in {"create", "end"} else "error")
        assert run["attempts"][0]["chat_end_unconfirmed"] is True
        assert "Check the Retell dashboard before retrying." in run["error"]
        assert "private-" not in json.dumps(run)
        assert steps == ["/create-chat"] + (
            ["/create-chat-completion", "/end-chat/private-chat"] if phase == "end" else []
        )


@pytest.mark.parametrize(
    "status, read_status, changes",
    [
        (202, None, {}),
        (503, None, {}),
        (400, 200, {"chat_id": "wrong"}),
        (400, 200, {"agent_id": "wrong"}),
        (400, 200, {"chat_status": "ongoing"}),
        (400, 200, "duplicate"),
        (400, 202, {}),
        (400, 403, {}),
        (400, 200, {}),
    ],
)
def test_retell_chat_verifies_second_end_before_repeating(
    tmp_path, monkeypatch, status, read_status, changes
):
    monkeypatch.setenv("STUDIO_RETELL_KEY", "private-key")
    monkeypatch.setenv("STUDIO_RETELL_AGENT_ID", "desk")
    chats = []
    closed = []
    reads = []

    async def respond(self, request):
        if request.url.path == "/create-chat":
            chats.append(f"private-{len(chats)}")
            return httpx.Response(201, json={"chat_id": chats[-1]})
        if request.url.path == "/create-chat-completion":
            return httpx.Response(200, json={"messages": [{"role": "agent", "content": "Ok"}]})
        if request.method == "GET":
            reads.append(request.url.path)
            record = {
                "chat_id": "private-1",
                "agent_id": "desk",
                "chat_status": "ended",
                "transcript": "private-transcript",
            }
            if changes == "duplicate":
                content = '{"chat_status":"ongoing",' + json.dumps(record)[1:]
                return httpx.Response(read_status, content=content)
            return httpx.Response(read_status, json=record | changes)
        assert request.method == "PATCH" and request.url.path == "/end-chat/" + chats[-1]
        closed.append(chats[-1])
        return httpx.Response(status if len(chats) == 2 else 204)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    init(tmp_path, examples=True)
    path = tmp_path / "studio.yaml"
    project = yaml.safe_load(path.read_text())
    next(s for s in project["scenarios"] if s["id"] == "confirm")["repeats"] = 3
    path.write_text(yaml.safe_dump(project))
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        body = {"target": "retell", "selection": "confirm", "key": "once"}
        ids = client.post("/api/runs", json=body).json()["ids"]
        run = wait(client, ids[0])
        assert client.post("/api/runs", json=body).json()["ids"] == ids
        assert reads == (["/get-chat/private-1"] if status == 400 else [])
        if read_status == 200 and not changes:
            assert chats == closed == ["private-0", "private-1", "private-2"]
            assert run["execution"] == "completed"
        else:
            assert chats == closed == ["private-0", "private-1"]
            assert run["execution"] == "error" and "attempt 2" in run["error"]
        assert "private-" not in json.dumps(run)


async def test_end_empty_session(tmp_path):
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    try:
        id = studio.launch("confirm", "", None, True, None)[0]
        await asyncio.sleep(0.05)
        studio.send(id, None)
        await studio.jobs[id]
        assert studio.get(id)["execution"] == "cancelled"
        assert studio.get(id)["attempts"][0]["execution"] == "cancelled"
    finally:
        await studio.stop()


async def test_cleanup_preserves_primary_failure(tmp_path):
    from agent_studio.sdk import Adapter

    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    session = AsyncMock()
    session.start.side_effect = ConnectionError("startup")
    session.close.side_effect = RuntimeError("cleanup")
    studio.registry["broken"] = Adapter(lambda: session, "1")
    try:
        id = studio.launch("confirm", "", "broken", False, None)[0]
        await studio.jobs[id]
        row = studio.get(id)
        assert row["error"].startswith("ConnectionError")
        assert row["attempts"][0]["cleanup_error"] == "RuntimeError"
    finally:
        await studio.stop()


@pytest.mark.parametrize(
    ("outcomes", "expected"),
    [
        ([("completed", "inconclusive"), ("completed", "fail")], 1),
        ([("completed", "fail"), ("error", "unjudged")], 1),
        ([("error", "fail")], 1),
        ([("error", "pass")], 2),
        ([("completed", "inconclusive")], 2),
        ([("completed", "pass")], 0),
    ],
)
def test_wait_exit_precedence(monkeypatch, capsys, outcomes, expected):
    from agent_studio import cli

    rows = [
        {"execution": execution, "verdict": verdict, "busy": False}
        for execution, verdict in outcomes
    ]

    def call(method, path, **body):
        if method == "POST":
            return {"ids": [f"{i:032d}" for i in range(len(rows))]}
        return rows[int(path.split("/")[-1])]

    monkeypatch.setattr(cli, "call", call)
    monkeypatch.setattr("sys.argv", ["agent-studio", "run", "booking", "--wait"])
    assert cli.main() == expected
    assert json.loads(capsys.readouterr().out) == rows


@pytest.mark.parametrize("phase", ["initial", "rejudge", "before_start"])
async def test_cancel_grading(tmp_path, phase):
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    started = asyncio.Event()

    async def blocked_judge(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    try:
        if phase != "initial":
            (id,) = studio.launch("confirm", "", None, False, None)
            await studio.jobs[id]
            original = studio.get(id)
            assert original["verdict"] == "pass"
            studio.pin(id)
        definition = studio.project()["definition"]
        definition["scenarios"][1]["checks"][0]["kind"] = "judge"
        studio.save(studio.project()["revision"], None, definition)
        studio.judge = AsyncMock()
        studio.judge.complete.side_effect = blocked_judge
        if phase == "initial":
            (id,) = studio.launch("confirm", "", None, False, None)
        else:
            studio.rejudge(id)
        task = studio.jobs[id]
        if phase != "before_start":
            await asyncio.wait_for(started.wait(), timeout=3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        run = studio.get(id)
        assert run["execution"] == "completed" and not run["busy"]
        assert "cancelled" in run["grading_error"]
        assert studio.history()[0]["grading_error"] == run["grading_error"]
        assert "error" not in run
        if phase == "initial":
            assert run["verdict"] == "inconclusive" and not run["grades"]
        else:
            assert run["grades"] == original["grades"] and run["verdict"] == "pass"
            assert run["attempts"] == original["attempts"]
        studio.judge = None
        studio.rejudge(id)
        await studio.jobs[id]
        updated = studio.get(id)
        assert not updated.get("grading_error") and not studio.history()[0]["grading_error"]
        assert len(updated["grades"]) == len(run["grades"]) + 1
        assert updated["verdict"] == "inconclusive"
        if phase != "initial":
            assert studio.compare(id)["before"] == "pass"
    finally:
        await studio.stop()


@pytest.mark.parametrize("status", [422, 500])
async def test_mcp_error_visibility(status, monkeypatch):
    from mcp import Client

    response = httpx.Response(
        status,
        request=httpx.Request("PUT", "http://127.0.0.1/api/project"),
        json={"detail": "stale revision" if status == 422 else "private failure"},
    )
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: response)
    async with Client(mcp_server()) as session:
        result = await session.call_tool("save", {"revision": "old", "source": "test"})
    assert result.is_error
    assert ("stale revision" in result.content[0].text) == (status == 422)
    assert "private failure" not in result.content[0].text


def test_scripted_interruption_limits(client):
    project = client.get("/api/project").json()
    definition = project["definition"]
    scenario = definition["scenarios"][0]
    for turn, delay in [(1, 0), (3, 0), (2, -1), (2, 10001), (2, True)]:
        scenario["interrupt"] = {"turn": turn, "after_ms": delay}
        with pytest.raises(ValueError):
            Scenario.model_validate(scenario)
    scenario["interrupt"] = {"turn": 2, "after_ms": 250}
    with pytest.raises(ValueError):
        Scenario.model_validate(dict(scenario, persona="Continue", max_turns=1))
    with pytest.raises(ValueError):
        Check(kind="interruption", name="Verify", expect="sent")
    assert client.put(
        "/api/project", json={"revision": project["revision"], "definition": definition}
    ).is_success
    for selection in ("booking", "reschedule"):
        result = client.post("/api/runs", json={"selection": selection})
        assert result.status_code == 422 and "audio target with caller synthesis" in result.text
    assert client.get("/api/runs").json() == []


def test_hosted_profiles(monkeypatch, tmp_path):
    for name, value in {
        "VAPI_KEY": "legacy-secret",
        "VAPI_ASSISTANT_ID": "old-id",
        "VAPI_PROFILES": "qa, lab",
        "VAPI_QA_KEY": "qa-secret",
        "VAPI_QA_ORG_ID": "qa-org",
        "VAPI_QA_ASSISTANT_ID": "qa-id",
        "VAPI_QA_SQUAD_ID": "team-id",
        "VAPI_LAB_KEY": "lab-secret",
        "VAPI_LAB_ORG_ID": "lab-org",
        "VAPI_LAB_ASSISTANT_ID": "lab-id",
        "RETELL_PROFILES": "qa",
        "RETELL_QA_KEY": "retell-secret",
        "RETELL_QA_AGENT_ID": "retell-id",
    }.items():
        monkeypatch.setenv("STUDIO_" + name, value)
    requests = []

    async def respond(self, request):
        key = request.headers["authorization"]
        path = request.url.path
        requests.append((key, path))
        data = json.loads(request.content or "{}")
        if request.url.host == "api.retellai.com":
            assert key == "Bearer retell-secret"
            if path == "/get-chat-agent/retell-id":
                return httpx.Response(200, json={"agent_id": "retell-id"})
            if path == "/create-chat":
                assert data == {"agent_id": "retell-id"}
                return httpx.Response(200, json={"chat_id": "session"})
            if path == "/end-chat/session":
                assert request.method == "PATCH"
                return httpx.Response(204)
            assert path == "/create-chat-completion" and data["chat_id"] == "session"
            return httpx.Response(
                200, json={"messages": [{"role": "agent", "content": "Thursday"}]}
            )
        assert request.url.host == "api.vapi.ai"
        if path != "/chat":
            org = "lab-org" if key == "Bearer lab-secret" else "qa-org"
            return httpx.Response(200, json={"id": path.split("/")[-1], "orgId": org})
        field = "squadId" if "squadId" in data else "assistantId"
        assert data[field] == expected_id
        return httpx.Response(
            200, json={"id": "session", "output": [{"role": "assistant", "content": "Thursday"}]}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        project = client.get("/api/project").json()
        assert not requests
        for target, account, expected_id, paths in [
            ("vapi", "legacy", "old-id", ["/chat"]),
            ("vapi.qa", "qa", "qa-id", ["/assistant/qa-id", "/chat"]),
            ("vapi-squad.qa", "qa", "team-id", ["/squad/team-id", "/chat"]),
            ("vapi.lab", "lab", "lab-id", ["/assistant/lab-id", "/chat"]),
            (
                "retell.qa",
                "retell",
                "retell-id",
                [
                    "/get-chat-agent/retell-id",
                    "/create-chat",
                    "/create-chat-completion",
                    "/end-chat/session",
                ],
            ),
        ]:
            assert project["targets"][target]["tools"] == "external"
            payload = {"target": target, "selection": "confirm"}
            run = wait(client, client.post("/api/runs", json=payload).json()["ids"][0])
            assert run["execution"] == "completed" and run["target"] == target
            assert requests == [(f"Bearer {account}-secret", path) for path in paths]
            requests.clear()
            public = json.dumps([project, run])
            assert all(value not in public for value in ("-secret", "-org", expected_id))


@pytest.mark.parametrize(
    "target, status, body",
    [
        ("vapi", 200, {"id": "a", "orgId": "wrong"}),
        ("vapi", 200, {"id": "wrong", "orgId": "org"}),
        ("vapi", 200, {"id": "a"}),
        ("retell.qa", 200, {"agent_id": "wrong"}),
        ("retell.qa", 403, {"detail": "private"}),
    ],
)
def test_hosted_lookup_blocks_chat(monkeypatch, tmp_path, target, status, body):
    monkeypatch.setenv("STUDIO_VAPI_KEY", "private")
    monkeypatch.setenv("STUDIO_VAPI_ASSISTANT_ID", "a")
    monkeypatch.setenv("STUDIO_VAPI_ORG_ID", "org")
    monkeypatch.setenv("STUDIO_RETELL_PROFILES", "qa")
    monkeypatch.setenv("STUDIO_RETELL_QA_KEY", "private")
    monkeypatch.setenv("STUDIO_RETELL_QA_AGENT_ID", "a")
    requests = []

    async def respond(self, request):
        requests.append((request.method, request.content))
        return httpx.Response(status, json=body)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        payload = {"target": target, "selection": "confirm"}
        run = wait(client, client.post("/api/runs", json=payload).json()["ids"][0])
        assert requests == [("GET", b"")]
        assert run["execution"] == "error" and run["verdict"] == "inconclusive"
        assert "profile" in run["error"] and "private" not in json.dumps(run)
        assert not run["attempts"][0]["events"]


@pytest.mark.parametrize(
    "field, value",
    [
        ("PROFILES", "qa,qa"),
        ("PROFILES", "default"),
        ("PROFILES", "a.b"),
        ("QA_ASSISTANT_ID", ""),
        ("QA_ASSISTANT_ID", "../bad"),
        ("QA_KEY", " "),
        ("QA_ORG_ID", ""),
    ],
)
def test_hosted_profile_never_inherits_defaults(monkeypatch, field, value):
    for prefix in ("STUDIO_VAPI_", "STUDIO_VAPI_QA_"):
        monkeypatch.setenv(prefix + "KEY", "secret")
        monkeypatch.setenv(prefix + "ASSISTANT_ID", "agent")
        monkeypatch.setenv(prefix + "ORG_ID", "org")
    monkeypatch.setenv("STUDIO_VAPI_PROFILES", "qa")
    monkeypatch.setenv("STUDIO_VAPI_" + field, value)
    with pytest.raises(ValueError, match="STUDIO_VAPI_"):
        hosted()


def test_calibrate_reference_and_reject_stale_updates(client):
    project = client.get("/api/project").json()
    scenario = project["definition"]["scenarios"][1]
    scenario["checks"].append({"name": "Time", "kind": "judge", "expect": "Gives a time"})
    assert client.put(
        "/api/project", json={"definition": project["definition"], "revision": project["revision"]}
    ).is_success
    id = client.post("/api/runs", json={"selection": "confirm"}).json()["ids"][0]
    original = wait(client, id)
    path = "/api/runs/" + id
    label = {"grade": 1, "attempt": 1, "check": "Time", "expected": "pass"}
    for invalid in [
        {"check": "Give the date and time"},
        {"attempt": 0},
        {"grade": 2},
        {"grade": False},
        {"attempt": 2},
        {"expected": "maybe"},
    ]:
        assert client.post(path + "/calibration", json=label | invalid).status_code == 422
    report = client.post(path + "/calibration", json=label).json()
    assert report == {
        "labeled": 1,
        "total": 1,
        "matched": 0,
        "compared": 0,
        "rows": [{"attempt": 1, "check": "Time", "expected": "pass", "actual": None}],
    }
    assert client.post(path + "/calibration", json=label | {"expected": "fail"}).status_code == 422
    updated = client.get(path).json()
    assert updated["calibration"] == [report]
    assert updated["grades"] == original["grades"]
    removed = client.post(
        path + "/calibration", json=label | {"expected": "unset", "previous": "pass"}
    )
    assert removed.json()["labeled"] == 0


async def test_calibration_per_attempt_survives_rejudging_and_restart(tmp_path):
    init(tmp_path, examples=True)
    path = tmp_path / "studio.yaml"
    project = yaml.safe_load(path.read_text())
    scenario = project["scenarios"][1]
    scenario.update(repeats=2, checks=[{"name": "Time", "kind": "judge", "expect": "Gives a time"}])
    path.write_text(yaml.safe_dump(project))
    w = Workspace(tmp_path)
    try:
        (id,) = w.launch("confirm", "", None, False, None)
        with pytest.raises(ValueError, match="finished"):
            w.calibrate(id, 1, 1, "Time", "pass", "unset")
        await w.jobs[id]
        original = w.get(id)
        gate = w.verification(id)
        w.calibrate(id, 1, 1, "Time", "pass", "unset")
        w.calibrate(id, 1, 2, "Time", "fail", "unset")
    finally:
        await w.stop()

    w = Workspace(tmp_path)
    try:
        w.judge = AsyncMock()
        w.judge.identity = lambda: {"model": "fixture"}
        w.judge.complete.return_value = '{"outcome":"pass","reason":"Gives a time","evidence":[2]}'
        w.rejudge(id)
        await w.jobs[id]
        current = w.snapshot(id)
        first, second = current["calibration"]
        assert first["matched"] == first["compared"] == 0
        assert second["matched"] == 1 and second["compared"] == 2
        assert second["labeled"] == second["total"] == 2
        assert [r["expected"] for r in second["rows"]] == ["pass", "fail"]
        assert current["grades"][0] == original["grades"][0]
        assert current["attempts"] == original["attempts"]
        assert current["verdict"] == "pass" and w.verification(id) == gate
        scenario["checks"][0]["expect"] = "Gives a date"
        path.write_text(yaml.safe_dump(project))
        w.rejudge(id)
        await w.jobs[id]
        first, second, third = w.snapshot(id)["calibration"]
        assert first["labeled"] == second["labeled"] == 2 and third["labeled"] == 0
        assert w.judge.complete.await_count == 4
    finally:
        await w.stop()


def test_rejudge_launch_uses_saved_members_and_one_project_revision(client):
    ids = client.post("/api/runs", json={"selection": "booking"}).json()["ids"]
    original = [wait(client, i) for i in ids]
    path = "/api/runs/" + ids[1]
    gate = client.get(path + "/verification").json()
    before = client.get(path + "/launch-grades").json()
    project = client.get("/api/project").json()
    definition = project["definition"]
    definition["suites"]["booking"] = ["confirm"]
    definition["scenarios"][0]["checks"] = definition["scenarios"][0]["checks"][:1]
    definition["scenarios"][1]["checks"] = [
        {"kind": "judge", "name": "Time", "expect": "States the time"}
    ]
    assert client.put(
        "/api/project", json={"revision": project["revision"], "definition": definition}
    ).is_success
    submit = path + "/rejudge-launch"
    assert client.post(submit, json={"revision": before["revision"]}).status_code == 422
    preview = client.get(path + "/launch-grades").json()
    assert [row["id"] for row in preview["rows"]] == ids
    assert preview["judge_checks"] == 1 and preview["judge"] is None
    assert "events" not in json.dumps(preview)
    body = {"revision": preview["revision"]}
    result = client.post(submit, json=body)
    assert result.status_code == 202 and result.json()["ids"] == ids
    for i, old in zip(ids, original):
        new = wait(client, i)
        assert new["attempts"] == old["attempts"]
        assert new["grades"][:-1] == old["grades"]
    assert client.post(submit, json=body).status_code == 422
    rows = client.get(path + "/launch-grades").json()["rows"]
    assert [(r["grade"], r["verdict"]) for r in rows] == [(2, "pass"), (2, "inconclusive")]
    assert client.get(path + "/verification").json() == gate
    assert gate["decision"] == "block"
    assert len(client.get("/api/runs").json()) == 2


def test_rejudge_both_launches_with_one_preview(client):
    def launch(selection, target):
        ids = client.post("/api/runs", json={"selection": selection, "target": target}).json()[
            "ids"
        ]
        for id in ids:
            wait(client, id)
        return ids

    before = launch("booking", "demo-fixed")
    after = launch("booking", "demo")
    other = launch("confirm", "demo")
    path = "/api/runs/" + after[1]
    report = client.get(path + "/regressions").json()
    for baseline in [after[0], other[0]]:
        assert client.get(path + "/launch-grades?baseline=" + baseline).status_code == 422
    preview = client.get(path + "/launch-grades?baseline=" + before[0]).json()
    assert [r["launch"] for r in preview["rows"]] == [before[0]] * 2 + [after[0]] * 2
    submit = path + "/rejudge-launch"
    body = {"revision": preview["revision"]}
    assert client.post(submit, json=body).status_code == 422
    body["baseline"] = before[1]
    assert client.post(submit, json=body).json()["ids"] == before + after
    for id in before + after:
        assert len(wait(client, id)["grades"]) == 2
    assert client.post(submit, json=body).status_code == 422
    assert client.get(path + "/regressions").json() == report
    assert len(client.get("/api/runs").json()) == 5


async def test_launch_rejudge_preflight_and_interruption(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        first, second = w.launch("booking", "", None, False, None)
        await asyncio.gather(*w.jobs.values())
        original = w.get(first)
        definition = w.project()["definition"]
        definition["suites"] = {}
        removed = definition["scenarios"].pop()
        w.save(w.project()["revision"], None, definition)
        preview = w.launch_grades(first)
        assert preview["rows"][1]["missing"]
        with pytest.raises(ValueError, match="no longer exists"):
            w.launch_grades(first, preview["revision"])
        assert not w.jobs and w.get(first) == original
        definition["scenarios"].append(removed)
        w.save(w.project()["revision"], None, definition)
        preview = w.launch_grades(first)
        w.db.execute(f"""CREATE TEMP TRIGGER stop_write BEFORE UPDATE ON runs
                         WHEN NEW.id='{second}' BEGIN SELECT RAISE(ABORT, 'write failed'); END""")
        with pytest.raises(Exception, match="write failed"):
            w.launch_grades(first, preview["revision"])
        assert not w.jobs and w.get(first) == original
        w.db.execute("DROP TRIGGER stop_write")
        w.registry.clear()
        w.launch_grades(first, preview["revision"])
        with pytest.raises(ValueError, match="busy"):
            w.launch_grades(second, w.launch_grades(second)["revision"])
        w.jobs[first].cancel()
        await asyncio.gather(*w.jobs.values(), return_exceptions=True)
        cancelled, completed = w.launch_grades(first)["rows"]
        assert cancelled["grade"] == 1 and "cancelled" in cancelled["grading_error"]
        assert completed["grade"] == 2 and not completed["grading_error"]
        assert w.get(first)["attempts"] == original["attempts"]
        assert w.verification(second)["decision"] == "block"
    finally:
        await w.stop()


async def test_launch_preview_binds_judge_and_only_sends_on_confirmation(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        ids = w.launch("booking", "", None, False, None)
        await asyncio.gather(*w.jobs.values())
        project = w.project()
        definition = project["definition"]
        definition["scenarios"][1]["checks"] = [
            {"kind": "judge", "name": "Time", "expect": "States time"}
        ]
        w.save(project["revision"], None, definition)
        preview = w.launch_grades(ids[0])
        w.judge = AsyncMock()
        w.judge.identity = lambda: {"model": "fixture"}
        w.judge.complete.return_value = '{"outcome":"pass","reason":"States time","evidence":[2]}'
        with pytest.raises(ValueError, match="preview expired"):
            w.launch_grades(ids[0], preview["revision"])
        preview = w.launch_grades(ids[0])
        assert preview["judge"] == {"model": "fixture"} and preview["judge_checks"] == 1
        w.judge.complete.assert_not_awaited()
        w.launch_grades(ids[1], preview["revision"])
        await asyncio.gather(*w.jobs.values())
        w.judge.complete.assert_awaited_once()
        assert w.get(ids[1])["grades"][1]["verdict"] == "pass"
    finally:
        await w.stop()


async def test_launch_preview_expires_on_restart_with_same_judge_label(tmp_path, monkeypatch):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        ids = w.launch("booking", "", None, False, None)
        await asyncio.gather(*w.jobs.values())
        project = w.project()
        definition = project["definition"]
        definition["scenarios"][1]["checks"] = [
            {"kind": "judge", "name": "Time", "expect": "States time"}
        ]
        w.save(project["revision"], None, definition)
    finally:
        await w.stop()
    monkeypatch.setenv("STUDIO_JUDGE_MODEL", "fixture")
    monkeypatch.setenv("STUDIO_JUDGE_URL", "http://127.0.0.1:9001/v1")
    w = Workspace(tmp_path)
    try:
        before = w.launch_grades(ids[0])
    finally:
        await w.stop()
    monkeypatch.setenv("STUDIO_JUDGE_URL", "http://127.0.0.1:9002/different")
    w = Workspace(tmp_path)
    try:
        assert before["judge"] == w.launch_grades(ids[0])["judge"]
        with pytest.raises(ValueError, match="Review the launch again"):
            w.launch_grades(ids[0], before["revision"])
        assert not w.jobs
    finally:
        await w.stop()


async def test_repeated_cancellation_consumes_launch_preview(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        ids = w.launch("booking", "", None, False, None)
        await asyncio.gather(*w.jobs.values())
        for _ in range(2):
            revision = w.launch_grades(ids[0])["revision"]
            w.launch_grades(ids[0], revision)
            for task in w.jobs.values():
                task.cancel()
            await asyncio.gather(*w.jobs.values(), return_exceptions=True)
        assert all(row["grading_error"] for row in w.launch_grades(ids[0])["rows"])
        with pytest.raises(ValueError, match="preview expired"):
            w.launch_grades(ids[0], revision)
        assert not w.jobs
    finally:
        await w.stop()


def test_preview_shows_the_saved_form_yaml_without_writing(client):
    project = client.get("/api/project").json()
    project = client.put(
        "/api/project",
        json={"revision": project["revision"], "source": "# keep this\n" + project["source"]},
    ).json()
    project["definition"]["scenarios"][0]["name"] = "Change Friday"
    body = {"revision": project["revision"], "definition": project["definition"]}
    preview = client.post("/api/project/preview", json=body)
    assert preview.is_success
    changes = preview.json()
    assert "-# keep this" in changes["diff"] and "+  name: Change Friday" in changes["diff"]
    assert client.get("/api/project").json()["source"] == project["source"]
    assert client.put("/api/project", json=body).json()["source"] == changes["source"]
    assert client.post("/api/project/preview", json=body).status_code == 422


def test_preview_yaml_and_concurrent_save(client):
    project = client.get("/api/project").json()

    def draft(source):
        return client.post(
            "/api/project/preview", json={"revision": project["revision"], "source": source}
        )

    original = project["source"]
    assert draft(original).json() == {"source": original, "diff": ""}
    assert draft("version: 2").status_code == 422
    long = "# a\n" * 4001 + original
    assert draft(long).json() == {"source": long, "diff": None}
    proposed = draft(original + "\n# local").json()
    assert proposed["source"].endswith("# local") and "+# local" in proposed["diff"]
    assert client.put(
        "/api/project", json={"revision": project["revision"], "source": original + "\n# remote"}
    ).is_success
    assert (
        client.put(
            "/api/project", json={"revision": project["revision"], "source": proposed["source"]}
        ).status_code
        == 422
    )
    assert client.get("/api/project").json()["source"].endswith("# remote")


def test_failure_draft_is_unsaved_and_omits_observed_data(client):
    p = client.get("/api/project").json()
    ids = client.post("/api/runs", json={"selection": "booking"}).json()["ids"]
    original, control = [wait(client, i) for i in ids]
    path = "/api/runs/" + ids[0] + "/failure-draft"
    body = {"grade": 1, "attempt": 1}
    draft = client.post(path, json=body).json()
    rules = original["grades"][0]["policy"]["checks"]
    assert draft == {"id": "", "name": "", "target": "demo", "turns": ["", ""], "checks": rules[1:]}
    assert (
        client.post(path, json={**body, "include_caller": True}).json()["turns"]
        == original["scenario"]["turns"]
    )
    assert client.post(path, json={**body, "include_caller": "false"}).status_code == 422
    assert client.post(path, json={**body, "attempt": 2}).status_code == 422
    assert client.post(path, json={**body, "grade": 0}).status_code == 422
    assert (
        client.post("/api/runs/" + control["id"] + "/failure-draft", json=body).status_code == 422
    )
    assert client.get("/api/project").json()["source"] == p["source"]
    assert client.get("/api/runs/" + ids[0]).json() == original


async def test_failure_draft_uses_selected_grade_and_skips_voice_clips(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        (id,) = w.launch("reschedule", "", None, False, None)
        await w.jobs[id]
        run = w.get(id)
        run["target"] = "external"
        callers = [e for e in run["attempts"][0]["events"] if e["kind"] == "caller"]
        callers[0].update(text="Voice input · 1.0 s", data={"source": "audio"})
        callers[1]["text"] = "Private\nSecond line"
        w.store(run)
        project = w.project()
        definition = project["definition"]
        definition["scenarios"][0]["checks"] = [
            {"kind": "contains", "name": "Updated", "expect": "Wednesday"}
        ]
        w.save(project["revision"], None, definition)
        w.rejudge(id)
        await w.jobs[id]
        original = w.failure_draft(id, 1, 1, True)
        updated = w.failure_draft(id, 2, 1, True)
        assert original["target"] == "demo" and original["turns"] == ["", ""]
        assert [c["name"] for c in original["checks"]] == [
            "Book the requested day",
            "Confirm the requested day",
        ]
        assert [c["name"] for c in updated["checks"]] == ["Updated"]
    finally:
        await w.stop()


def test_manual_grade_validates_decision_and_client(client):
    project = client.get("/api/project").json()
    project["definition"]["scenarios"][1]["checks"] = [
        {"name": "Time", "kind": "manual", "expect": "Gives a time"}
    ]
    assert client.put(
        "/api/project", json={"definition": project["definition"], "revision": project["revision"]}
    ).is_success
    id = client.post("/api/runs", json={"selection": "confirm"}).json()["ids"][0]
    wait(client, id)
    path = "/api/runs/" + id + "/manual-grade"
    body = {"grade": 1, "attempt": 1, "check": "Time", "outcome": "pass", "reason": "At 10 AM"}
    private = "private review " * 600
    rejected = client.post(path, json=body | {"reason": private, "event": 2})
    assert rejected.status_code == 422 and "private review" not in rejected.text
    assert rejected.json()["detail"][0]["loc"] == ["body", "reason"]
    for invalid in [{}, {"event": True}, {"event": 2, "reason": "  "}, {"outcome": "maybe"}]:
        assert client.post(path, json=body | invalid).status_code == 422
    assert client.post(
        path, json=body | {"event": 2}, headers={"x-studio-client": "unknown"}
    ).is_success
    check = wait(client, id)["grades"][1]["attempts"][0]["checks"][0]
    assert (check["manual_client"], check["evidence"]) == ("api", [2])
    assert client.post(path, json=body | {"grade": 2, "outcome": "inconclusive"}).is_success


def test_triage_tracks_owner_without_changing_evidence_or_reporting_notes(client):
    baseline = client.post("/api/runs", json={"selection": "reschedule"}).json()["ids"][0]
    wait(client, baseline)
    id = client.post("/api/runs", json={"selection": "reschedule", "change": "fix-17"}).json()[
        "ids"
    ][0]
    path = "/api/runs/" + id
    before = wait(client, id)
    gate = client.get(path + "/verification").json()
    item = {
        "revision": 0,
        "grade": 1,
        "disposition": "investigating",
        "owner": " qa ",
        "note": "private evidence",
    }
    for invalid in [
        {"grade": True},
        {"revision": -1},
        {"grade": 0},
        {"owner": "x" * 81},
        {"note": "   "},
        {"disposition": "pass"},
    ]:
        assert client.post(path + "/triage", json=item | invalid).status_code == 422
    first = client.post(path + "/triage", json=item, headers={"x-studio-client": "cli"})
    assert first.json() == {"revision": 1}
    assert client.post(path + "/triage", json=item).status_code == 422
    summary = client.get("/api/runs?change=fix-17").json()[0]
    assert (summary["owner"], summary["disposition"]) == ("qa", "investigating")
    after = client.get(path).json()
    notes = after.pop("triage")
    assert after == before
    assert notes[0]["note"] == item["note"] and notes[0]["client"] == "cli"
    assert client.post(path + "/rejudge", json={}).is_success
    graded = wait(client, id)
    assert graded["triage"] == notes
    update = {
        "revision": 1,
        "grade": 1,
        "disposition": "resolved",
        "note": "Fixed in next revision",
    }
    assert client.post(path + "/triage", json=update).status_code == 422
    assert client.post(path + "/triage", json=update | {"grade": 2}).json() == {"revision": 2}
    assert client.get("/api/runs").json()[0]["owner"] == ""
    latest = client.get(path).json()
    assert latest["triage"][0] == notes[0]
    assert latest["triage"][1]["grade"] == 2
    assert latest["grades"] == graded["grades"]
    assert client.get(path + "/verification").json() == gate
    for url in [
        "/api/runs",
        "/api/changes",
        path + "/verification",
        path + "/launch-grades",
        path + "/regressions",
    ]:
        result = client.get(url)
        assert result.is_success and item["note"] not in result.text


def test_triage_rejects_active_session(client):
    id = client.post("/api/runs", json={"selection": "confirm", "manual": True}).json()["ids"][0]
    path = "/api/runs/" + id
    item = {"revision": 0, "grade": 0, "disposition": "expected", "note": "Still live"}
    reject = client.post(path + "/triage", json=item)
    assert reject.status_code == 422 and "Wait for" in reject.text
    client.post(path + "/cancel", json={})
    assert not wait(client, id).get("triage")


def test_report_http_requires_server_preview_and_forbids_destination(client):
    id = client.post("/api/runs", json={"selection": "confirm"}).json()["ids"][0]
    wait(client, id)
    path = f"/api/runs/{id}/"
    preview = client.post(path + "report-preview", json={}).json()
    assert "token" not in preview and json.loads(preview["text"])["decision"] == "pass"
    for data in [
        {"token": "a" * 32, "destination": "private"},
        {"token": "private"},
        {"token": "a" * 32},
    ]:
        response = client.post(path + "publish-report", json=data)
        assert response.status_code == 422 and "private" not in response.text


@pytest.mark.parametrize(
    ("selection", "reason", "remedy"),
    [
        ("private-missing", "unknown_selection", "Choose a scenario or suite"),
        ("confirm", "queue_full", "Wait for active runs"),
    ],
)
async def test_launch_rejection_contract(client, monkeypatch, selection, reason, remedy):
    from mcp import Client

    from agent_studio import cli

    launch = Workspace.launch

    def at_capacity(self, **params):
        self.jobs.update(dict.fromkeys(range(100)))
        try:
            return launch(self, **params)
        finally:
            self.jobs.clear()

    monkeypatch.setattr(Workspace, "launch", at_capacity)
    response = client.post("/api/runs", json={"selection": selection, "key": "retry-me"})
    assert response.status_code == 422
    assert response.json()["reason"] == reason
    assert remedy in response.json()["detail"]
    assert "private-missing" not in response.text
    assert client.get("/api/launches/retry-me").json()["ids"] == []
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: response)
    with pytest.raises(cli.StudioInputError, match=reason + ".*" + remedy):
        cli.run(selection)
    async with Client(mcp_server()) as session:
        result = await session.call_tool("run", {"selection": selection})
        assert result.is_error
        assert reason in result.content[0].text and remedy in result.content[0].text


def test_semantic_preview_names_changed_turns_rules_and_references(client):
    p = client.get("/api/project").json()
    d = p["definition"]
    scenario = d["scenarios"][0]
    scenario["turns"].pop()
    removed = scenario["checks"].pop()
    scenario["target"] = "demo-fixed"
    d["fixtures"] = {"short": scenario["turns"]}
    scenario["turns"] = "short"
    body = {"revision": p["revision"], "definition": d}
    preview = client.post("/api/project/preview", json=body).json()
    summary = " ".join(preview["summary"])
    for detail in ["reschedule", "Caller turns 2 → 1", removed["name"], "demo-fixed", "short"]:
        assert detail in summary
    assert client.get("/api/project").json()["source"] == p["source"]
    body = {"revision": p["revision"], "source": preview["source"]}
    assert client.put("/api/project", json=body).json()["source"] == preview["source"]


def test_preview_distinguishes_boolean_and_numeric_mock_values(client):
    p = client.get("/api/project").json()
    d = p["definition"]
    d["scenarios"][0]["mocks"] = {"book": {"result": True}}
    saved = client.put("/api/project", json={"revision": p["revision"], "definition": d}).json()
    d["scenarios"][0]["mocks"]["book"]["result"] = 1
    body = {"revision": saved["revision"], "definition": d}
    preview = client.post("/api/project/preview", json=body).json()
    assert "Mock responses changed" in " ".join(preview["summary"])


def test_preview_can_repair_invalid_on_disk_yaml(client, tmp_path):
    from agent_studio.schema import digest

    original = client.get("/api/project").json()["source"]
    invalid = "scenarios: ["
    (tmp_path / "studio.yaml").write_text(invalid)
    body = {"revision": digest(invalid), "source": original}
    preview = client.post("/api/project/preview", json=body)
    assert preview.is_success
    assert preview.json()["source"] == original and "-scenarios: [" in preview.json()["diff"]
    assert "summary" not in preview.json()
    assert (tmp_path / "studio.yaml").read_text() == invalid
    assert client.post("/api/project/preview", json=body | {"source": invalid}).status_code == 422
    assert client.put("/api/project", json=body).is_success


def test_save_follows_a_linked_project_and_keeps_its_mode(tmp_path, monkeypatch):
    root = tmp_path / "work"
    init(root, examples=True)
    linked = tmp_path / "shared" / "studio.yaml"
    linked.parent.mkdir()
    (root / "studio.yaml").rename(linked)
    linked.chmod(0o664)
    (root / "studio.yaml").symlink_to(linked)
    w = Workspace(root)
    try:
        p = w.project()
        source = p["source"] + "\n# reviewed\n"
        saved = w.save(p["revision"], source, None)
        assert (root / "studio.yaml").is_symlink() and linked.read_text() == source
        assert linked.stat().st_mode & 0o777 == 0o664

        def fail(*args):
            raise OSError("disk")

        monkeypatch.setattr("agent_studio.workspace.os.replace", fail)
        with pytest.raises(OSError, match="disk"):
            w.save(saved["revision"], source + "# lost\n", None)
        assert linked.read_text() == source and list(linked.parent.iterdir()) == [linked]
    finally:
        w.resources.close()


async def test_tools_tell_clients_which_actions_are_destructive():
    from agent_studio.cli import ADDITIVE, EXTERNAL, READ_ONLY

    assert READ_ONLY | ADDITIVE | EXTERNAL <= set(commands) and not READ_ONLY & ADDITIVE
    hints = {t.name: t.annotations for t in await mcp_server().list_tools()}
    for name in (
        "delete_recording",
        "remove_account",
        "publish_report",
        "save",
        "run",
        "launch_plan_start",
    ):
        assert hints[name].destructive_hint and not hints[name].read_only_hint
    assert hints["launch_plan_start"].open_world_hint
    assert hints["launch_plan_preview"].read_only_hint
    assert not hints["launch_plan_preview"].open_world_hint
    assert hints["show"].read_only_hint and not hints["show"].destructive_hint
    assert not hints["triage"].read_only_hint and not hints["triage"].destructive_hint


@pytest.mark.parametrize(
    "value,expect,outcome",
    [
        (True, "true", "pass"),
        (True, "True", "pass"),
        (True, "false", "fail"),
        (None, "null", "pass"),
        (3, "3", "pass"),
        ({"a": 1}, '{"a": 1}', "pass"),
        ({"a": 1}, "{'a': 1}", "pass"),
        ("yes", "yes", "pass"),
        ("yes", '"yes"', "fail"),
    ],
)
async def test_tool_values_match_their_json_spelling(value, expect, outcome):
    rule = Check(name="value", kind="argument", tool="book", field="ok", expect=expect)
    event = {"id": 1, "turn": 1, "kind": "tool", "name": "book", "data": {"ok": value}}
    result = await check(rule, {"execution": "completed", "events": [event]}, True, None)
    assert result["outcome"] == outcome
    if value is True and outcome == "fail":
        assert result["reason"] == "Expected ok = false. Received true."
