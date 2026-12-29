import asyncio
import base64
import json
import os
import socket
import wave
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from websockets.asyncio.server import serve

from agent_studio import cli
from agent_studio.adapters import adapters
from agent_studio.api import create_app
from agent_studio.providers import HostedTargetError
from agent_studio.voice_worker import VapiCall
from agent_studio.workspace import Workspace, init

pytest.importorskip("pipecat")


@pytest.fixture
def account(monkeypatch):
    for key in list(os.environ):
        if key.startswith("STUDIO_"):
            monkeypatch.delenv(key)
    for name, value in {
        "VAPI_PROFILES": "qa",
        "VAPI_QA_ASSISTANT_ID": "test-agent",
        "VAPI_QA_SQUAD_ID": "test-team",
        "VAPI_QA_ORG_ID": "test-org",
        "VAPI_QA_KEY": "secret-test-key",
        "VAPI_VOICE_PROFILES": "qa",
        "TTS_URL": "http://localhost:8080",
        "TTS_MODEL": "synth",
        "TTS_VOICE": "alex",
        "STT_URL": "http://localhost:8080",
        "STT_MODEL": "listen",
    }.items():
        monkeypatch.setenv("STUDIO_" + name, value)
    requests = []
    call = {
        "id": "call-1",
        "orgId": "test-org",
        "transport": {
            "provider": "vapi.websocket",
            "websocketCallUrl": "wss://api.vapi.ai/call-1/transport",
        },
    }

    async def respond(self, request):
        assert request.headers["authorization"] == "Bearer secret-test-key"
        assert request.url.host == "api.vapi.ai"
        requests.append(request.url.path)
        if request.method == "GET":
            target = {"id": request.url.path.split("/")[-1], "orgId": "test-org"}
            if request.url.path.startswith("/squad/"):
                target["members"] = [{"assistantId": "test-agent"}]
            else:
                target["firstMessage"] = "Hello"
            return httpx.Response(200, json=target)
        assert request.url.path == "/call"
        payload = json.loads(request.content)
        assert payload.pop("transport") == {
            "provider": "vapi.websocket",
            "audioFormat": {"format": "pcm_s16le", "container": "raw", "sampleRate": 24000},
        }
        assert payload in ({"squadId": "test-team"}, {"assistantId": "test-agent"})
        return httpx.Response(200, json={**payload, **call})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    return requests, call


def test_calls_require_explicit_voice_account(account, monkeypatch):
    monkeypatch.delenv("STUDIO_VAPI_VOICE_PROFILES")
    assert "vapi-voice.qa" not in adapters()[0]
    monkeypatch.setenv("STUDIO_VAPI_VOICE_PROFILES", "absent")
    with pytest.raises(ValueError, match="STUDIO_VAPI_PROFILES"):
        adapters()
    monkeypatch.delenv("STUDIO_STT_URL")
    with pytest.raises(ValueError, match="STUDIO_STT"):
        adapters()


@pytest.mark.parametrize(
    "invalid",
    [
        {"orgId": "other"},
        {
            "transport": {
                "provider": "vapi.websocket",
                "websocketCallUrl": "wss://api.vapi.ai/call-1/transport",
                "audioFormat": {"sampleRate": 16000},
            }
        },
        {
            "transport": {
                "provider": "vapi.websocket",
                "websocketCallUrl": "wss://phone-call-websocket.aws-us-west-2-backend-production1.vapi.ai.example.org/call-1/transport",
            }
        },
        {"id": "../different"},
        {"squadId": "other"},
        {
            "transport": {
                "provider": "vapi.websocket",
                "websocketCallUrl": "wss://elsewhere.test/transport",
            }
        },
        {
            "transport": {
                "provider": "vapi.websocket",
                "websocketCallUrl": "wss://api.vapi.ai/different/transport",
            }
        },
    ],
)
async def test_calls_reject_unexpected_identity_or_socket(account, invalid):
    requests, call = account
    call["squadVersion"] = "v2"
    call.update(invalid)
    session = adapters()[0]["vapi-squad-voice.qa"].factory()
    with pytest.raises(HostedTargetError):
        await session.create()
    assert session.deployment_check("vapi-squad-v2") is None
    assert requests == ["/squad/test-team", "/assistant/test-agent", "/call"]


@pytest.mark.parametrize(
    "target,expected,other",
    [
        ("vapi-voice.qa", "vapi-assistant-v2", "vapi-squad-v3"),
        ("vapi-squad-voice.qa", "vapi-squad-v3", "vapi-assistant-v2"),
    ],
)
async def test_call_version_is_scoped_to_requested_target(account, target, expected, other):
    requests, call = account
    call.update(assistantVersion="v2", squadVersion="v3")
    session = adapters()[0][target].factory()
    await session.create()
    assert session.deployment_check(expected) == {"observed": expected, "matches": True}
    scope = expected.rpartition("-")[0]
    assert session.deployment_check(scope + "-v1") == {"observed": expected, "matches": False}
    for label in (
        None,
        other,
        "staging",
        "retell-v2",
        scope + "-v0",
        scope + "-v02",
        expected + "-qa",
    ):
        assert session.deployment_check(label) == {"observed": expected}
    assert requests.count("/call") == 1
    call.pop("assistantVersion")
    call.pop("squadVersion")
    await session.create()
    assert session.deployment_check(expected) is None


@pytest.mark.parametrize("version", [None, 2, ["v2"], "v0", "v01", "v٢", "v2\n", "v" + "1" * 65])
async def test_invalid_squad_version_never_falls_back_to_member(account, version):
    _, call = account
    call.update(squadVersion=version, assistantVersion="v1")
    session = adapters()[0]["vapi-squad-voice.qa"].factory()
    assert await session.create() == "call-1"
    assert session.deployment_check("vapi-squad-v1") is None


@pytest.mark.parametrize(
    "url",
    [
        "ws://phone-call-websocket.vapi-prod-3-backend-1.vapi.ai/call-1/transport",
        "wss://phone-call-websocket.vapi-prod-3-backend-1.vapi.ai.example.org/call-1/transport",
        "wss://phone-call-websocket.vapi-prod-3-backend-1.vapi.ai@other.test/call-1/transport",
        "wss://phone-call-websocket.vapi-prod-x-backend-1.vapi.ai/call-1/transport",
        "wss://phone-call-websocket.vapi-prod-3-backend-1.vapi.ai:443/call-1/transport",
        "wss://phone-call-websocket.vapi-prod-3-backend-1.vapi.ai/call-2/transport",
        "wss://phone-call-websocket.vapi-prod-3-backend-1.vapi.ai/call-1/transport?token=secret",
        "wss://phone-call-websocket.vapi-prod-3-backend-1.vapi.ai/call-1/transport#fragment",
    ],
)
async def test_call_requires_exact_secure_websocket_address(account, url):
    _, call = account
    call["transport"]["websocketCallUrl"] = url
    session = adapters()[0]["vapi-squad-voice.qa"].factory()
    with pytest.raises(HostedTargetError, match="WebSocket") as error:
        await session.create()
    assert session.url is None and url not in str(error.value)


@pytest.mark.parametrize(
    ("invalid", "reason", "verified"),
    [
        ({"orgId": "other"}, "identity", False),
        ({"transport": None}, "connection details", True),
        ({"transport": {"provider": "private"}}, "provider", True),
        ({"transport": {"provider": "vapi.websocket", "audioFormat": {}}}, "audio format", True),
        ({"transport": {"provider": "vapi.websocket"}}, "missing", True),
        (
            {"transport": {"provider": "vapi.websocket", "websocketCallUrl": "wss://private"}},
            "WebSocket path",
            True,
        ),
        (
            {
                "transport": {
                    "provider": "vapi.websocket",
                    "websocketCallUrl": "wss://private/call-1/transport",
                }
            },
            "WebSocket host",
            True,
        ),
        ({}, "audio connection failed", True),
    ],
)
async def test_call_setup_error_preserves_only_verified_receipt(
    account, tmp_path, monkeypatch, invalid, reason, verified
):
    from unittest.mock import AsyncMock

    requests, call = account
    call.update(invalid)
    start = AsyncMock(side_effect=ConnectionError("private"))
    monkeypatch.setattr("agent_studio.voice_worker.PcmCall.start", start)
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    try:
        (run_id,) = studio.launch("confirm", "", "vapi-squad-voice.qa", False, None)
        await studio.jobs[run_id]
        row = studio.get(run_id)
        assert requests == ["/squad/test-team", "/assistant/test-agent", "/call"]
        assert start.await_count == (0 if invalid else 1)
        assert row["execution"] == "error" and row["verdict"] == "inconclusive"
        assert reason in row["error"]
        assert all(
            value not in json.dumps(row) for value in ("wss://", "private", "secret-test-key")
        )
        (attempt,) = row["attempts"]
        assert attempt["execution"] == "error" and not attempt["events"]
        if verified:
            assert attempt["call_id"] == "call-1"
            assert "Refresh call details" in row["error"]
        else:
            assert "call_id" not in attempt
    finally:
        await studio.stop()


@pytest.mark.parametrize(
    ("role", "label"), [("TTS", "Caller voice"), ("STT", "Reply transcription")]
)
async def test_offline_wyoming_does_not_create_a_vapi_call(account, role, label, monkeypatch):
    from wyoming.event import Event, async_read_event, async_write_event

    requests, _ = account
    session = adapters()[0]["vapi-voice.qa"].factory()
    asr = []
    probes = []

    async def bridge(reader, writer):
        try:
            probe = await async_read_event(reader)
            if probe:
                probes.append(probe.type)
                await async_write_event(Event(type="info", data={"asr": asr}), writer)
        finally:
            writer.close()
            await writer.wait_closed()

    # Reserve a loopback port without listening on it.
    async with await asyncio.start_server(bridge, "127.0.0.1", 0, start_serving=False) as server:
        port = server.sockets[0].getsockname()[1]
        session.speech_env[f"STUDIO_{role}_URL"] = f"wyoming://127.0.0.1:{port}"
        with pytest.raises(HostedTargetError, match=label + ".*Wyoming.*No Vapi call"):
            await session.create()
        assert not requests
        await server.start_serving()
        monkeypatch.setenv("STUDIO_PORT", str(port))
        for live in (False, True):
            session.live = live
            with pytest.raises(HostedTargetError, match=label + ".*Studio.*No Vapi call"):
                await session.create()
        assert not requests
        monkeypatch.delenv("STUDIO_PORT")
        if role == "STT":
            for live in (False, True):
                session.live = live
                with pytest.raises(HostedTargetError, match="Wyoming speech recognizer.*No Vapi"):
                    await session.create()
            assert not requests
            asr.append(
                {
                    "name": "whisper",
                    "installed": True,
                    "models": [{"name": "base", "installed": True}],
                }
            )
        session.live = False
        assert await session.create() == "call-1"
        assert requests.count("/call") == 1
        assert probes == (["describe"] * 3 if role == "STT" else [])


@pytest.mark.parametrize("created", [True, False])
async def test_vapi_startup_deadline_preserves_recovery_action(
    account, tmp_path, monkeypatch, created
):
    async def stall(self):
        await asyncio.Event().wait()

    timeout = asyncio.timeout
    monkeypatch.setattr(
        asyncio, "timeout", lambda seconds: timeout(0 if seconds == 60 else seconds)
    )
    monkeypatch.setattr(VapiCall, "start" if created else "create", stall)
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    try:
        (run_id,) = studio.launch("confirm", "", "vapi-voice.qa", False, None)
        await studio.jobs[run_id]
        run = studio.get(run_id)
        assert run["execution"] == "error" and run["verdict"] == "inconclusive"
        assert ("call_id" in run["attempts"][0]) == created
        assert ("Refresh call details" if created else "Vapi call logs") in run["error"]
    finally:
        await studio.stop()


async def test_squad_greeting_and_invalid_call(account, monkeypatch):
    from unittest.mock import AsyncMock

    session = adapters()[0]["vapi-squad-voice.qa"].factory()
    client = session.factory()
    monkeypatch.setattr(session, "factory", lambda: client)
    squad = {
        "members": [{"assistant": {"firstMessage": "Hi"}}],
        "membersOverrides": {"firstMessageMode": "assistant-waits-for-user"},
    }
    monkeypatch.setattr(client, "verify", AsyncMock(return_value=squad))
    monkeypatch.setattr(client, "post", AsyncMock(return_value=[]))
    with pytest.raises(HostedTargetError, match="Unexpected Vapi call response"):
        await session.create()
    assert not session.expect_greeting


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (403, b"private"),
        (429, b"private"),
        (502, b"private"),
        (201, b"private"),
        (201, b'{"id":"private-A","id":"private-B"}'),
        (201, b"\x80private"),
    ],
)
async def test_call_creation_error_hides_provider_body(account, monkeypatch, status, body):
    original = httpx.AsyncHTTPTransport.handle_async_request

    async def respond(self, request):
        if request.method == "POST":
            return httpx.Response(status, content=body)
        return await original(self, request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    session = adapters()[0]["vapi-voice.qa"].factory()
    reason = f"HTTP {status}" if status >= 400 else "could not confirm"
    with pytest.raises(HostedTargetError, match=reason) as error:
        await session.create()
    assert "private" not in str(error.value) and "before retrying" in str(error.value)


async def test_squad_member_requires_same_organization(account, monkeypatch):
    async def respond(self, request):
        assert request.method == "GET"
        if request.url.path == "/squad/test-team":
            return httpx.Response(
                200,
                json={
                    "id": "test-team",
                    "orgId": "test-org",
                    "members": [{"assistantId": "other"}],
                },
            )
        assert request.url.path == "/assistant/other"
        return httpx.Response(200, json={"id": "other", "orgId": "another-org"})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    with pytest.raises(HostedTargetError, match="does not match"):
        await adapters()[0]["vapi-squad-voice.qa"].factory().create()


async def test_voice_profiles_bind_calls_and_receipts_to_one_organization(account, monkeypatch):
    monkeypatch.setenv("STUDIO_VAPI_PROFILES", "qa,lab")
    monkeypatch.setenv("STUDIO_VAPI_VOICE_PROFILES", "qa,lab")
    monkeypatch.setenv("STUDIO_VAPI_LAB_ORG_ID", "lab-org")
    monkeypatch.setenv("STUDIO_VAPI_LAB_ASSISTANT_ID", "test-agent")
    monkeypatch.setenv("STUDIO_VAPI_LAB_KEY", "lab-key")
    calls = []

    async def respond(self, request):
        assert request.url.host == "api.vapi.ai"
        org = {"Bearer secret-test-key": "test-org", "Bearer lab-key": "lab-org"}[
            request.headers["authorization"]
        ]
        if request.url.path == "/assistant/test-agent":
            return httpx.Response(200, json={"id": "test-agent", "orgId": org})
        if request.method == "POST":
            assert request.url.path == "/call"
            assert json.loads(request.content)["assistantId"] == "test-agent"
            calls.append(org)
            return httpx.Response(
                200,
                json={
                    "orgId": org,
                    "id": org,
                    "assistantId": "test-agent",
                    "transport": {
                        "provider": "vapi.websocket",
                        "websocketCallUrl": f"wss://api.vapi.ai/{org}/transport",
                    },
                },
            )
        call = request.url.path.removeprefix("/call/")
        return httpx.Response(
            200, json={"id": call, "orgId": call, "assistantId": "test-agent", "status": "ended"}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    registry, _ = adapters()
    qa, lab = (registry[f"vapi-voice.{name}"].factory() for name in ("qa", "lab"))
    ids = await asyncio.gather(qa.create(), lab.create())
    assert ids == ["test-org", "lab-org"]
    for session, own, other in [(qa, ids[0], ids[1]), (lab, ids[1], ids[0])]:
        assert await session.details(own) == {"status": "ended"}
        with pytest.raises(ValueError, match="Cannot verify"):
            await session.details(other)
    assert sorted(calls) == ["lab-org", "test-org"]


async def check_missing_tool_on_rejudge(studio, row):
    project = studio.project()
    scenario = next(
        s for s in project["definition"]["scenarios"] if s["id"] == row["scenario"]["id"]
    )
    scenario["checks"].append(
        {
            "name": "Look up booking",
            "kind": "tool",
            "tool": "lookup",
            "expect": "called",
        }
    )
    studio.save(project["revision"], None, project["definition"])
    studio.rejudge(row["id"])
    await studio.jobs[row["id"]]
    revised = studio.get(row["id"])
    original, current = revised["grades"]
    assert original["verdict"] == "pass"
    assert current["verdict"] == revised["verdict"] == "inconclusive"
    spoken, missing = current["attempts"][0]["checks"]
    assert spoken["outcome"] == "pass"
    assert missing["reason"] == "No observable tool for lookup."
    assert missing["evidence"] == []
    assert revised["attempts"] == row["attempts"]


@asynccontextmanager
async def call_server(monkeypatch, mode):
    # Exercise the real worker against synthetic speech and loopback HTTP and WebSocket servers.
    utterances = []
    ended = asyncio.Event()
    hangup = asyncio.Event()

    async def speech(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        size = int(headers.lower().split(b"content-length: ")[1].split(b"\r")[0])
        body = await reader.readexactly(size)
        if headers.startswith(b"POST /audio/speech "):
            utterances.append(json.loads(body)["input"])
            audio = BytesIO()
            with wave.open(audio, "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", "none"))
                wav.writeframes(b"aa" * 1600)
            response = audio.getvalue()
        else:
            assert headers.startswith(b"POST /audio/transcriptions ")
            assert bytes(1920) not in body
            reply = "Ticket 417 is in the oven." if mode == "ticket" else "Thursday at 10"
            phrase = "Hello" if b"gg" * 50 in body else reply
            if mode == ("empty_greeting" if phrase == "Hello" else "empty_reply"):
                phrase = ""
            response = json.dumps({"text": phrase}).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + response)
        await writer.drain()
        writer.close()

    async def bot(ws):
        if mode == "late":
            await asyncio.sleep(3.2)
        await ws.send(b"gg" * 1600)
        await ws.send(bytes(38400))
        if mode == "hangup":
            await hangup.wait()
            return
        active = False
        async for item in ws:
            assert isinstance(item, bytes) and len(item) <= 960
            if any(item):
                active = True
            elif active:
                active = False
                if mode == "ticket":
                    # A number at the end can need more than 1.2 s of quiet audio.
                    async with asyncio.timeout(5):
                        for _ in range(80):
                            assert await ws.recv() == bytes(960)
                await ws.send('{"type":"transcript","text":"DO NOT GRADE"}')
                await ws.send(b"bb" * 1600)
                if mode in {"final", "broken"}:
                    await ws.close(code=1000 if mode == "final" else 1011)
                    return
        ended.set()

    async with (
        await asyncio.start_server(speech, "127.0.0.1", 0) as http,
        serve(bot, "127.0.0.1", 0) as ws,
    ):
        for role in ("TTS", "STT"):
            monkeypatch.setenv(
                f"STUDIO_{role}_URL", f"http://127.0.0.1:{http.sockets[0].getsockname()[1]}"
            )
        create = VapiCall.create

        async def loopback(self):
            call_id = await create(self)
            assert self.url == "wss://api.vapi.ai/call-1/transport"
            self.url = f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}"
            return call_id

        monkeypatch.setattr(VapiCall, "create", loopback)
        yield utterances, ended, hangup


@pytest.mark.parametrize(
    "mode",
    ["script", "empty_greeting", "empty_reply", "hangup", "cancel", "final", "late", "broken"],
)
async def test_call_through_worker(account, tmp_path, monkeypatch, mode):
    requests, call = account
    call["assistantVersion"] = "v3"
    async with call_server(monkeypatch, mode) as (utterances, ended, hangup):
        init(tmp_path, examples=True)
        studio = Workspace(tmp_path)
        try:
            manual = mode in {"hangup", "cancel", "final", "broken"}
            (run_id,) = studio.launch(
                "confirm" if manual else "reschedule",
                "",
                "vapi-squad-voice.qa" if manual else "vapi-voice.qa",
                manual,
                None,
                record=True,
                deployment="vapi-assistant-v2",
            )
            job = studio.jobs[run_id]
            if manual:
                async with asyncio.timeout(20):
                    while not job.done() and studio.get(run_id)["execution"] != "waiting":
                        await asyncio.sleep(0.02)
                    assert studio.get(run_id)["execution"] == "waiting"
                    assert requests == ["/squad/test-team", "/assistant/test-agent", "/call"]
                    if mode in {"final", "broken"}:
                        studio.send(run_id, "When?")
                        await job
                        row = studio.get(run_id)
                        assert row["execution"] == ("completed" if mode == "final" else "error")
                        assert row["verdict"] == ("pass" if mode == "final" else "inconclusive")
                        assert row["attempts"][0]["recording"] == (
                            "available" if mode == "final" else "unavailable"
                        )
                        if mode == "final":
                            await check_missing_tool_on_rejudge(studio, row)
                            assert requests == [
                                "/squad/test-team",
                                "/assistant/test-agent",
                                "/call",
                            ]
                        return
                    if mode == "hangup":
                        hangup.set()
                    else:
                        job.cancel()
                    await job
                row = studio.get(run_id)
                assert row["execution"] == ("cancelled" if mode == "cancel" else "error")
                assert row["verdict"] == "inconclusive"
                assert row["attempts"][0]["recording"] == "unavailable"
                assert ended.is_set() == (mode == "cancel")
                assert not utterances
                return
            await asyncio.wait_for(job, 25)
            row = studio.get(run_id)
            if mode == "empty_reply":
                assert row["execution"] == "error" and row["verdict"] == "inconclusive"
                assert [e["kind"] for e in row["attempts"][0]["events"]] == ["caller"]
                return
            assert row["execution"] == "completed", row.get("error")
            assert requests == ["/assistant/test-agent", "/call"]
            assert ended.is_set()
            assert utterances == ["I need to move my appointment.", "Friday morning, please."]
            assert all(
                s not in json.dumps(row) for s in ("secret-test-key", "DO NOT GRADE", "wss://")
            )
            part = row["attempts"][0]
            assert part["call_id"] == "call-1"
            assert part["deployment_check"] == {"observed": "vapi-assistant-v3", "matches": False}
            if mode == "empty_greeting":
                assert part["greeting_unavailable"] and "greeting" not in part
            else:
                assert part["greeting"] == "Hello"
            assert part["recording"] == "available"
            replies = [e for e in part["events"] if e["kind"] == "agent"]
            assert [e["turn"] for e in replies] == [1, 2]
            assert all(
                e["text"] == "Thursday at 10" and e["data"]["source"] == "audio" for e in replies
            )
        finally:
            hangup.set()
            await studio.stop()
        studio = Workspace(tmp_path)
        try:
            assert studio.get(run_id)["attempts"][0] == part
        finally:
            await studio.stop()


@pytest.fixture
async def ticket_server(account, monkeypatch):
    from examples.pipecat.booking import app

    server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="off"))
    with socket.create_server(("127.0.0.1", 0)) as sock:
        port = sock.getsockname()[1]
        monkeypatch.setenv("STUDIO_PIPECAT_URL", f"ws://127.0.0.1:{port}/tickets")
        monkeypatch.setenv("STUDIO_PIPECAT_RESULTS", "1")
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            yield
        finally:
            server.should_exit = True
            await task


async def test_same_ticket_on_pipecat_and_vapi(ticket_server, account, tmp_path, monkeypatch):
    requests, _ = account
    async with call_server(monkeypatch, "ticket") as (utterances, ended, _):
        init(tmp_path)
        source = Path(__file__).parents[1] / "examples/vapi_pizza/studio.yaml"
        (tmp_path / "studio.yaml").write_bytes(source.read_bytes())
        studio = Workspace(tmp_path)
        try:
            (local,) = studio.launch("pizza-status", "", "pipecat", False, None)
            (voice,) = studio.launch("pizza-status", "", "vapi-squad-voice.qa", False, None)
            await asyncio.wait_for(asyncio.gather(studio.jobs[local], studio.jobs[voice]), 30)
            runs = [studio.get(i) for i in (local, voice)]
            for run in runs:
                assert run["execution"] == "completed", run.get("error")
                assert run["verdict"] == "pass"
                reply = run["attempts"][0]["events"][-1]
                assert reply["kind"] == "agent"
                assert run["grades"][0]["attempts"][0]["checks"][0]["evidence"] == [reply["id"]]
            caller, request, result, _ = runs[0]["attempts"][0]["events"]
            assert utterances == [caller["text"]]
            assert request["kind"] == "tool" and request["name"] == "check_status"
            assert request["data"] == {"ticket": "417"}
            assert result["kind"] == "result" and result["data"] == {"status": "in the oven"}
            assert ended.is_set() and runs[1]["attempts"][0]["call_id"] == "call-1"
            report = studio.regression_report(voice, local)
            assert report["rows"][0]["status"] == "setup_changed"

            project = studio.project()
            case = next(s for s in project["definition"]["scenarios"] if s["id"] == "pizza-status")
            case["checks"].append(
                {"name": "Lookup", "kind": "tool", "tool": "check_status", "expect": "called"}
            )
            studio.save(project["revision"], None, project["definition"])
            preview = studio.launch_grades(voice, baseline=local)
            studio.launch_grades(voice, preview["revision"], baseline=local)
            await asyncio.gather(studio.jobs[local], studio.jobs[voice])
            for run in runs:
                current = studio.get(run["id"])
                assert current["attempts"] == run["attempts"]
                assert current["grades"][0] == run["grades"][0]
            local_grade, voice_grade = [studio.get(i)["grades"][1] for i in (local, voice)]
            assert local_grade["verdict"] == "pass"
            assert local_grade["attempts"][0]["checks"][1]["evidence"] == [request["id"]]
            spoken, missing = voice_grade["attempts"][0]["checks"]
            assert voice_grade["verdict"] == "inconclusive" and spoken["outcome"] == "pass"
            assert missing["reason"] == "No observable tool for check_status."
            assert missing["evidence"] == []
            assert studio.regression_report(voice, local) == report
            assert requests == ["/squad/test-team", "/assistant/test-agent", "/call"]
        finally:
            await studio.stop()


@pytest.mark.parametrize("mode", ["script", "live", "overlap", "after_silence", "streaming_tail"])
async def test_interruption_requires_new_reply(monkeypatch, mode):
    from unittest.mock import AsyncMock

    from agent_studio import pcm

    async def bot(ws):
        await ws.send(b"gg" * 320)
        async for item in ws:
            if isinstance(item, str):
                return
            if item == b"aa" * 320:
                await asyncio.sleep(0.05)
                await ws.send(b"xx" * 320)
            if item.startswith(b"bb"):
                await ws.send(b"xx" * 320)
                if mode == "streaming_tail":
                    # Each old packet wakes the listener. Silence must still be paced.
                    loop = asyncio.get_running_loop()
                    start = loop.time()
                    for _ in range(10):
                        assert not any(await ws.recv())
                        await ws.send(b"xx" * 80)
                    assert loop.time() - start >= 0.15
                    await asyncio.sleep(0.35)
                elif mode == "after_silence":
                    # The old reply ends during the correction. Wait for 800 ms of caller silence.
                    while any(await ws.recv()):
                        pass
                    for _ in range(39):
                        assert not any(await ws.recv())
                    await asyncio.sleep(0.6)
                else:
                    await asyncio.sleep(0.1 if mode == "overlap" else 0.35)
                await ws.send(b"yy" * 320)

    async def recognize(wav):
        if b"gg" * 20 in wav:
            return "Hello"
        assert (b"xx" * 20 in wav) == (mode == "overlap") and b"yy" * 20 in wav
        return "New reply"

    correction = b"bb" * (24000 if mode == "after_silence" else 320)
    monkeypatch.setattr(pcm, "transcribe", recognize)
    monkeypatch.setattr(
        pcm,
        "caller_audio",
        AsyncMock(side_effect=lambda t, rate: b"aa" * 320 if t == "first" else correction),
    )
    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}",
            mode == "live",
            None,
            24000,
            True,
            settings={"type": "vapi"},
        )
        try:
            async with asyncio.timeout(7):
                assert await session.start() == {"greeting": "Hello"}
                text = (
                    "first"
                    if mode == "live"
                    else {"text": "first", "interrupt": "stop", "after_ms": 0}
                )
                events = []
                async for event in session.turn(text):
                    if isinstance(event, dict):
                        if event["window"] and not events:
                            await session.interrupt(
                                {
                                    "window": event["window"],
                                    "pcm": base64.b64encode(b"bb" * 320).decode(),
                                    "duration_ms": 20,
                                }
                            )
                    else:
                        events.append(event)
                if mode == "overlap":
                    assert [e.kind for e in events] == ["interruption", "interruption"]
                    assert events[-1].data == {"status": "ambiguous", "transcript": "New reply"}
                    return
                assert [e.kind for e in events] == ["interruption", "agent"]
                assert events[0].data["status"] == "sent" and events[-1].text == "New reply"
        finally:
            await session.close()


@pytest.mark.parametrize(
    "region",
    ["aws-us-west-2-backend-production1", "vapi-prod-3-backend-1", "vapi-prod-12-backend-34"],
)
async def test_regional_socket_and_pcm(account, region):
    from agent_studio.pcm import caller_audio

    _, call = account
    url = f"wss://phone-call-websocket.{region}.vapi.ai/call-1/transport"
    call["transport"]["websocketCallUrl"] = url
    call["transport"]["audioFormat"] = {
        "sampleRate": 24000,
        "format": "pcm_s16le",
        "container": "raw",
    }
    session = adapters()[0]["vapi-voice.qa"].factory()
    assert await session.create() == "call-1" and session.url == url
    pcm = await caller_audio({"pcm": base64.b64encode(b"ab" * 16000).decode()}, 24000)
    assert len(pcm) == 48000 and any(pcm)


async def test_caller_first_and_partial_correction(monkeypatch):
    from unittest.mock import AsyncMock

    from agent_studio import pcm

    async def bot(ws):
        await ws.recv()
        await ws.send(b"xx" * 320)
        await ws.wait_closed()

    monkeypatch.setattr(
        pcm,
        "caller_audio",
        AsyncMock(side_effect=lambda t, rate: b"aa" * 320 if t == "first" else b"bb" * 960),
    )
    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}", False, None, 24000, False
        )
        try:
            async with asyncio.timeout(2):
                assert await session.start() is None
                send = session.socket.send
                frames = 0

                async def partial(chunk):
                    nonlocal frames
                    if chunk.startswith(b"bb"):
                        frames += 1
                        if frames == 2:
                            raise ConnectionError("send failed")
                    await send(chunk)

                monkeypatch.setattr(session.socket, "send", partial)
                with pytest.raises(ConnectionError, match="send failed"):
                    async for _ in session.turn(
                        {"text": "first", "interrupt": "stop", "after_ms": 0}
                    ):
                        pytest.fail("Partial send was acknowledged")
                assert frames == 2
        finally:
            await session.close()


async def test_account_scoped_call_details(account, tmp_path, monkeypatch):
    result = {
        "orgId": "test-org",
        "id": "call-1",
        "squadId": "test-team",
        "status": "ended",
        "endedReason": "customer-ended-call",
        "cost": 0.0012,
        "artifact": {
            "transcript": "private",
            "presignedUrl": "private",
            "structuredOutputs": {
                "confirmed": {"name": "Booked", "result": False, "internal": "private"},
                "time": {"result": {"day": "Friday", "count": 0}},
            },
            "assistantActivations": [
                {"assistantId": "private-a"},
                {"assistantId": "private-b"},
                {"assistantId": "private-a"},
            ],
        },
    }
    reads = []

    async def handle(self, request):
        assert request.method == "GET" and str(request.url) == "https://api.vapi.ai/call/call-1"
        assert request.headers["authorization"] == "Bearer secret-test-key"
        reads.append(request.url.path)
        return httpx.Response(200, json=result)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    init(tmp_path)
    studio = Workspace(tmp_path)
    run = {
        "id": "a" * 32,
        "busy": False,
        "target": "vapi-squad-voice.qa",
        "grades": [{"verdict": "fail"}],
        "attempts": [
            {"events": []},
            {"call_id": "call-1", "events": [{"kind": "caller", "text": "hello"}]},
        ],
    }
    studio.store(run)
    try:
        for index in [0, 1, 3]:
            with pytest.raises(ValueError):
                await studio.refresh_call(run["id"], index)
        assert not reads
        data = await studio.refresh_call(run["id"], 2)
        assert data == {
            "checked": data["checked"],
            "status": "ended",
            "cost_usd": 0.0012,
            "end_reason": "customer-ended-call",
            "assistant_sequence": [1, 2, 1],
        }
        before = studio.get(run["id"])
        preview = await studio.refresh_call(run["id"], 2, outputs_only=True)
        assert json.loads(preview["json"]) == {
            "confirmed": {"name": "Booked", "result": False},
            "time": {"result": {"day": "Friday", "count": 0}},
        }
        assert studio.get(run["id"]) == before
        assert "private" not in json.dumps(before) and "Friday" not in json.dumps(before)
        for field in ["id", "squadId", "orgId"]:
            original = result[field]
            result[field] = "mismatch"
            with pytest.raises(ValueError, match="Cannot verify"):
                await studio.refresh_call(run["id"], 2)
            with pytest.raises(ValueError, match="Cannot verify"):
                await studio.refresh_call(run["id"], 2, outputs_only=True)
            result[field] = original
        assert len(reads) == 8
        for invalid in [None, {}, [], {"a": {}}, {"a": {"result": "private" * 5000}}]:
            result["artifact"]["structuredOutputs"] = invalid
            with pytest.raises(ValueError, match="structured outputs") as error:
                await studio.refresh_call(run["id"], 2, outputs_only=True)
            assert "private" not in str(error.value)
        assert studio.get(run["id"]) == before
    finally:
        await studio.stop()
    studio = Workspace(tmp_path)
    try:
        saved = studio.get(run["id"])
        assert saved["attempts"][1].pop("vapi") == data and saved == run
        result.update(cost=0, artifact={}, endedReason=None)
        latest = await studio.refresh_call(run["id"], 2)
        assert (
            latest["cost_usd"] == 0
            and "assistant_sequence" not in latest
            and "end_reason" not in latest
        )
        result.update(cost=True, artifact={"assistantActivations": [{}]})
        latest = await studio.refresh_call(run["id"], 2)
        assert set(latest) == {"checked", "status"}
    finally:
        await studio.stop()


async def test_call_refresh_rechecks_storage_after_fetch(account, tmp_path, monkeypatch):
    init(tmp_path)
    studio = Workspace(tmp_path)
    run = {
        "id": "b" * 32,
        "target": "vapi-voice.qa",
        "attempts": [{"call_id": "call-1", "recording": "available"}],
        "busy": False,
    }
    studio.store(run)

    async def fetch(self, call_id):
        run["attempts"][0]["recording"] = "deleted"
        studio.store(run)
        return {"status": "ended"}

    monkeypatch.setattr(VapiCall, "details", fetch)
    try:
        await studio.refresh_call(run["id"], 1)
        assert studio.get(run["id"])["attempts"][0]["recording"] == "deleted"

        async def rotate(self, call_id):
            del studio.registry[run["target"]]
            return {"status": "ended"}

        monkeypatch.setattr(VapiCall, "details", rotate)
        with pytest.raises(ValueError, match="account changed"):
            await studio.refresh_call(run["id"], 1)
    finally:
        await studio.stop()


def test_call_outputs_client_uses_saved_attempt_only(account, tmp_path, monkeypatch):
    init(tmp_path)
    run_id = "c" * 32

    async def read(self, id, attempt, *, outputs_only=False):
        assert (id, attempt, outputs_only) == (run_id, 2, True)
        return {"json": '{"confirmed":false}'}

    monkeypatch.setattr(Workspace, "refresh_call", read)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:

        def route(method, url, **kwargs):
            assert method == "POST" and kwargs["json"] == {}
            response = client.post(httpx.URL(url).path, json={})
            assert response.headers["cache-control"] == "no-store"
            return response

        monkeypatch.setattr(httpx, "request", route)
        assert cli.call_outputs(run_id, 2) == {"json": '{"confirmed":false}'}


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
@pytest.mark.parametrize("method", ["details", "outputs"])
async def test_call_stops_reading_oversized_or_encoded_record(
    account, monkeypatch, encoding, method
):
    chunks = 0

    class LargeRecord(httpx.AsyncByteStream):
        async def __aiter__(self):
            nonlocal chunks
            for _ in range(12):
                chunks += 1
                yield b" " * 1024 * 1024

    async def respond(self, request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={"content-encoding": encoding}, stream=LargeRecord())

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    registry, _ = adapters()
    call = registry["vapi-voice.qa"].factory()
    with pytest.raises(ValueError, match="Cannot verify"):
        await getattr(call, method)("call-1")
    assert chunks == (5 if encoding == "identity" else 0)
