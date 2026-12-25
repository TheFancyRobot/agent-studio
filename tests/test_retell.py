"""Offline Retell web call lifecycle and WebRTC audio checks."""

import asyncio
import json
from array import array

import httpx
import pytest
from pydantic import SecretStr

from agent_studio.providers import HostedTargetError
from agent_studio.retell import RetellCall
from agent_studio.voice_worker import CallTransportError

AGENT = {
    "agent_id": "desk",
    "version": 2,
    "response_engine": {"type": "retell-llm", "llm_id": "fixture", "version": 1},
}
RECORD = {
    "agent_id": "desk",
    "agent_version": 2,
    "call_type": "web_call",
    "call_id": "call_demo",
    "call_status": "registered",
}
RELAY = {
    "urls": "turns:turn.retellai.com:443",
    "username": "temporary-user",
    "credential": "temporary-password",
}
GATEWAY = {
    "call_id": "call_demo",
    "transport": "gateway",
    "access_token": "ephemeral-ticket",
    "ice_servers": [{"urls": ["stun:unused.invalid"]}, {**RELAY, "urls": [RELAY["urls"]]}],
}
SETTINGS = {"type": "retell", "call_id": "call_demo", "relay": RELAY}


@pytest.fixture
def api(monkeypatch):
    requests = []
    responses = {
        "/get-agent/desk": AGENT.copy(),
        "/get-retell-llm/fixture": {"llm_id": "fixture", "version": 1, "start_speaker": "agent"},
        "/v3/create-web-call": GATEWAY.copy(),
        "/v2/get-call/call_demo": RECORD.copy(),
        "/v2/stop-call/call_demo": None,
    }

    async def handle(self, request):
        assert request.url.host == "api.retellai.com"
        assert request.headers["authorization"] == "Bearer fixture-private"
        path = request.url.path
        requests.append(path)
        item = responses[path]
        if request.method == "POST":
            if path == "/v3/create-web-call":
                assert json.loads(request.content) == {
                    "agent_id": "desk",
                    "agent_version": responses["/get-agent/desk"]["version"],
                }
            else:
                assert path == "/v2/stop-call/call_demo" and not request.content
        else:
            assert request.method == "GET"
            if "fixture" in path:
                assert request.url.params["version"] == "1"
        if isinstance(item, httpx.Response):
            return item
        return httpx.Response(200, json=item)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return RetellCall("desk", SecretStr("fixture-private")), requests, responses


@pytest.mark.parametrize("flow", [False, True])
async def test_retell_start_and_hangup(api, flow):
    call, requests, responses = api
    if flow:
        responses["/get-agent/desk"]["response_engine"] = {
            "type": "conversation-flow",
            "conversation_flow_id": "fixture",
            "version": 1,
        }
        responses["/get-conversation-flow/fixture"] = {
            "conversation_flow_id": "fixture",
            "version": 1,
            "start_speaker": "user",
        }
    assert await call.create() == "call_demo"
    assert call.expect_greeting != flow
    assert call.deployment_check("retell-v2") == {"observed": "retell-v2", "matches": True}
    assert call.deployment_check("retell-v3") == {"observed": "retell-v2", "matches": False}
    for label in (None, "staging", "retell-v02", "retell-v2-test"):
        assert call.deployment_check(label) == {"observed": "retell-v2"}
    assert call.socket_key == "ephemeral-ticket" and call.socket_settings == SETTINGS
    assert "fixture-private" not in str(call.speech_env)
    await call.close()
    assert call.socket_key == "" and call.socket_settings is None
    assert requests[-1] == "/v2/stop-call/call_demo" and requests.count("/v3/create-web-call") == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("agent_id", "other"),
        ("is_suspended", True),
        ("version", True),
        ("response_engine", {"type": "custom-llm"}),
        ("response_engine", {"type": "retell-llm", "llm_id": "../private", "version": 1}),
    ],
)
async def test_retell_preflight_denies_invalid_target_without_call(api, field, value):
    call, requests, responses = api
    responses["/get-agent/desk"][field] = value
    with pytest.raises(HostedTargetError):
        await call.create()
    await call.close()
    assert requests == ["/get-agent/desk"]


@pytest.mark.parametrize(
    "field,value", [("agent_id", "other"), ("call_id", "different"), ("call_type", "phone_call")]
)
async def test_retell_never_join_or_stop_mismatched_call(api, field, value):
    call, requests, responses = api
    responses["/v2/get-call/call_demo"][field] = value
    with pytest.raises(HostedTargetError, match="call logs"):
        await call.create()
    assert not call.socket_key
    assert call.deployment_check("retell-v2") is None
    with pytest.raises(ValueError, match="original Retell"):
        await call.details("call_demo")
    with pytest.raises(HostedTargetError, match="hangup"):
        await call.close()
    assert requests.count("/v2/get-call/call_demo") == 3
    assert "/v2/stop-call/call_demo" not in requests


async def test_retell_unsupported_gateway_keeps_verified_receipt(api):
    call, requests, responses = api
    responses["/v3/create-web-call"]["transport"] = "https://unknown.invalid"
    with pytest.raises(CallTransportError, match="Refresh call details") as failure:
        await call.create()
    assert failure.value.call_id == "call_demo" and not call.socket_key
    assert "ephemeral-ticket" not in str(failure.value)
    await call.close()
    assert requests[-1] == "/v2/stop-call/call_demo"


async def test_retell_details_are_bounded_and_do_not_restart_or_stop_finished_call(api):
    call, requests, responses = api
    await call.create()
    requests.clear()
    responses["/v2/get-call/call_demo"].update(
        call_status="ended",
        call_cost={"combined_cost": 3.1},
        disconnection_reason="user_hangup",
        transcript="private",
        recording_url="private",
    )
    assert await call.details("call_demo") == {
        "status": "ended",
        "cost_usd": 0.031,
        "end_reason": "user_hangup",
    }
    await call.close()
    assert requests == ["/v2/get-call/call_demo"] * 2
    for invalid in ("../elsewhere", "call/other", None):
        with pytest.raises(ValueError):
            await call.details(invalid)
    responses["/v2/get-call/call_demo"] = httpx.Response(200, content=b"x" * (4 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="original Retell"):
        await call.details("call_demo")
    assert len(requests) == 3


async def test_gateway_sends_pcm_and_only_a_session_token(monkeypatch):
    pytest.importorskip("aiortc")
    import aioice.ice
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

    from agent_studio import retell_audio

    monkeypatch.setattr(aioice.ice, "get_host_addresses", lambda **_: ["127.0.0.1"])
    gateway = RTCPeerConnection(RTCConfiguration(iceServers=[]))

    def loopback(config):
        assert config.iceTransportPolicy.value == "relay"
        (relay,) = config.iceServers
        assert relay.urls == RELAY["urls"] and relay.credential == RELAY["credential"]
        return RTCPeerConnection(RTCConfiguration(iceServers=[]))

    monkeypatch.setattr(retell_audio, "RTCPeerConnection", loopback)
    audio = retell_audio.RetellAudio(RELAY)
    reply = retell_audio.Caller()
    gateway.addTrack(reply)
    caller = asyncio.Future()
    control = asyncio.Future()
    gateway.on("track", caller.set_result)
    gateway.on("datachannel", control.set_result)
    calls = []

    async def handle(self, request):
        assert (
            request.url.host == "api.retellai.com"
            and request.headers["Authorization"] == "Bearer ephemeral-ticket"
        )
        path = "/webrtc-proxy/call_demo/v1/webrtc/sessions"
        calls.append(request.method)
        if request.method == "DELETE":
            assert request.url.path == path + "/demo"
            return httpx.Response(204)
        assert request.url.path == path and request.method == "POST"
        body = json.loads(request.content)
        assert body["identity"] == "client"
        assert "temporary-password" not in body["sdp"]
        await gateway.setRemoteDescription(RTCSessionDescription(type="offer", sdp=body["sdp"]))
        await gateway.setLocalDescription(await gateway.createAnswer())
        return httpx.Response(200, json={"session_id": "demo", "sdp": gateway.localDescription.sdp})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)

    def allow_fixture(sdp):
        with pytest.raises(ValueError, match="public UDP"):
            check(sdp)
        # A gateway may negotiate RTCP mux without a separate RTCP port.
        sdp = (
            "\r\n".join(line for line in sdp.splitlines() if not line.startswith("a=rtcp:"))
            + "\r\n"
        )
        public = sdp.replace("127.0.0.1", "8.8.8.8")
        tcp = "a=candidate:fixture 1 tcp 10 8.8.8.8 443 typ host tcptype passive\r\n"
        filtered = check(public.replace("a=candidate:", tcp + "a=candidate:"))
        assert "a=candidate:" in filtered and "tcptype" not in filtered
        assert "a=rtcp-mux" in filtered
        with pytest.raises(ValueError, match="public UDP"):
            check(public.replace(" udp ", " tcp "))
        return filtered.replace("8.8.8.8", "127.0.0.1")

    def allow_loopback(sdp):
        with pytest.raises(ValueError, match="relay"):
            check_offer(sdp)
        relayed = sdp.replace("127.0.0.1", "8.8.8.8").replace("typ host", "typ relay")
        check_offer(relayed)
        return sdp

    check_offer = retell_audio.relay_offer
    monkeypatch.setattr(retell_audio, "relay_offer", allow_loopback)
    check = retell_audio.check_answer
    monkeypatch.setattr(retell_audio, "check_answer", allow_fixture)
    try:
        async with asyncio.timeout(10):
            await audio.start("call_demo", "ephemeral-ticket")
            stream = aiter(audio)
            track = await caller
            # Send a 1 kHz pulse in each direction. WebRTC can start with silent frames.
            pulse = array("h", ([6000] * 24 + [-6000] * 24) * 20).tobytes()
            sent = received = False
            for _ in range(50):
                await audio.send(pulse)
                await reply.pending.put(pulse)
                frame = await track.recv()
                packet = await anext(stream)
                assert frame.sample_rate == 48000 and len(packet) == 1920
                sent |= max(memoryview(frame.planes[0]).cast("h")[: frame.samples]) > 1000
                received |= max(memoryview(packet).cast("h")) > 1000
                if sent and received:
                    break
            assert sent and received
            channel = await control
            assert channel.label == "control"
            channel.send('{"type":"status","state":"ended"}')
            assert all(len(part) == 1920 for part in [packet async for packet in stream])
    finally:
        await audio.close()
        await gateway.close()
    assert calls == ["POST", "DELETE"]


@pytest.mark.parametrize(
    "invalid",
    [
        "ephemeral-ticket",
        "call_ephemeral-ticket",
        "temporary-password",
        "call_temporary-password",
        "temporary-user",
        "fixture-private",
        "../bad",
        None,
        [],
    ],
)
async def test_retell_rejects_invalid_ticket_ids_before_cleanup(api, invalid):
    call, requests, responses = api
    responses["/v3/create-web-call"]["call_id"] = invalid
    with pytest.raises(HostedTargetError):
        await call.create()
    await call.close()
    assert requests[-1] == "/v3/create-web-call"
    assert call.call_id is None and not call.socket_key


async def test_retell_version_zero_is_comparable(api):
    call, _, responses = api
    responses["/get-agent/desk"]["version"] = 0
    responses["/v2/get-call/call_demo"]["agent_version"] = 0
    await call.create()
    assert call.deployment_check("retell-v0") == {"observed": "retell-v0", "matches": True}
    await call.close()


async def test_retell_rejects_boolean_agent_and_engine_versions(api):
    call, requests, responses = api
    engine = responses["/get-retell-llm/fixture"]
    engine["version"] = True
    with pytest.raises(HostedTargetError):
        await call.create()
    assert requests[-1].startswith("/get-retell-llm/")
    engine["version"] = 1
    responses["/get-agent/desk"]["version"] = 1
    responses["/v2/get-call/call_demo"]["agent_version"] = True
    with pytest.raises(CallTransportError):
        await call.create()
    assert not call.socket_key
    assert call.deployment_check("retell-v1") is None
    await call.close()


async def test_retell_registered_without_connection_is_not_an_ongoing_call(api):
    call, requests, responses = api
    await call.create()
    responses["/v2/stop-call/call_demo"] = httpx.Response(400)
    await call.close()
    assert requests[-2:] == ["/v2/stop-call/call_demo", "/v2/get-call/call_demo"]


async def test_retell_hangup_requires_confirmed_status(api):
    call, requests, responses = api
    await call.create()
    responses["/v2/get-call/call_demo"]["call_status"] = "unknown"
    with pytest.raises(HostedTargetError, match="hangup"):
        await call.close()
    assert "/v2/stop-call/call_demo" not in requests


@pytest.mark.parametrize(
    "outcome,refused",
    [
        ("failed", False),
        ("cancelled", False),
        ("completed", False),
        ("closing", False),
        ("closing", True),
        ("failed", True),
        ("cancelled", True),
        ("verifying", False),
        ("verifying", True),
        ("timeout", False),
    ],
)
async def test_retell_workspace_receipt_and_cleanup(api, tmp_path, monkeypatch, outcome, refused):
    import os

    from agent_studio.providers import Account, CatalogEntry
    from agent_studio.sdk import Event
    from agent_studio.workspace import Workspace, init

    pytest.importorskip("pipecat")
    pytest.importorskip("aiortc")
    for name in list(os.environ):
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("STUDIO_TTS_URL", "apple")
    monkeypatch.setenv("STUDIO_STT_URL", "http://localhost:5050")
    monkeypatch.setenv("STUDIO_STT_MODEL", "fixture")
    _, requests, responses = api
    connected = asyncio.Event()
    closing, release = asyncio.Event(), asyncio.Event()
    if refused:
        responses["/v2/stop-call/call_demo"] = httpx.Response(403, text="private")
    if outcome in ("verifying", "timeout"):
        record = RetellCall.record
        responses["/v2/get-call/call_demo"]["call_status"] = "ongoing"

        async def pause_readback(self, account, call_id):
            result = await record(self, account, call_id)
            if not connected.is_set():
                connected.set()
                if outcome == "timeout":
                    raise TimeoutError
                await asyncio.Future()
            return result

        monkeypatch.setattr(RetellCall, "record", pause_readback)
    if outcome == "closing":
        original = RetellCall.stop_if_active

        async def pause(self):
            closing.set()
            await release.wait()
            await original(self)

        monkeypatch.setattr(RetellCall, "stop_if_active", pause)

    async def start(self):
        assert self.socket_key == "ephemeral-ticket"
        assert self.socket_settings == SETTINGS
        responses["/v2/get-call/call_demo"]["call_status"] = "ongoing"
        if outcome == "failed":
            raise ConnectionError("private")
        connected.set()

    async def turn(self, text):
        if outcome == "cancelled":
            await asyncio.Future()
        yield Event(kind="agent", text="Thursday")

    monkeypatch.setattr("agent_studio.voice_worker.PcmCall.start", start)
    monkeypatch.setattr(RetellCall, "turn", turn)
    init(tmp_path, examples=True)
    studio = Workspace(tmp_path)
    try:
        account = Account(
            provider="retell", name="qa", key="fixture-private", voice=True, revision="a" * 32
        )
        studio.activate(account, "now", [CatalogEntry(kind="voice_agent", id="desk", name="Desk")])
        (target,) = studio.accounts["retell.qa"]["targets"]
        (baseline,) = studio.launch("confirm", "", "demo-fixed", False, None)
        await studio.jobs[baseline]
        (rid,) = studio.launch("confirm", "", target, False, None, deployment="retell-v1")
        task = studio.jobs[rid]
        if outcome in ("cancelled", "verifying"):
            await asyncio.wait_for(connected.wait(), 3)
            if outcome == "cancelled":
                assert studio.get(rid)["attempts"][0]["call_id"] == "call_demo"
            task.cancel()
        if outcome == "closing":
            await asyncio.wait_for(closing.wait(), 3)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            release.set()
        await asyncio.gather(task, return_exceptions=True)
        run = studio.get(rid)
        expected = {
            "closing": "cancelled",
            "verifying": "cancelled",
            "failed": "error",
            "timeout": "error",
        }.get(outcome, outcome)
        if outcome in ("verifying", "timeout"):
            assert requests.count("/v2/get-call/call_demo") >= 2
        assert run["execution"] == expected
        assert run["attempts"][0]["execution"] == expected
        check = (
            None
            if outcome in ("verifying", "timeout")
            else {"observed": "retell-v2", "matches": False}
        )
        assert run["attempts"][0].get("deployment_check") == check
        assert run["provenance"]["deployment"] == "retell-v1"
        row = studio.regression_report(rid, baseline)["rows"][0]
        if check:
            assert row["after"]["deployment_checks"] == [check]
        else:
            assert "deployment_checks" not in row["after"]
        assert "deployment_checks" not in row["before"]
        if refused:
            assert "confirm Retell hangup" in run["attempts"][0]["hangup_warning"]
            if outcome == "failed":
                assert "audio connection failed" in run["error"]
        else:
            assert "hangup_warning" not in run["attempts"][0]
        assert not run["busy"] and run["attempts"][0]["call_id"] == "call_demo"
        assert requests.count("/v2/stop-call/call_demo") == 1
        assert requests.count("/v3/create-web-call") == 1
        responses["/v2/get-call/call_demo"].update(
            call_status="ended",
            call_cost={"combined_cost": 2.5},
            recording_url="private",
            transcript="private",
        )
        before = requests.copy()
        with pytest.raises(ValueError, match="Vapi"):
            await studio.refresh_call(rid, 1, outputs_only=True)
        assert requests == before
        details = await studio.refresh_call(rid, 1)
        assert requests == before + ["/v2/get-call/call_demo"]
        assert details["status"] == "ended" and details["cost_usd"] == 0.025
        saved = studio.snapshot(rid)
        assert "vapi" not in saved["attempts"][0] and saved["attempts"][0]["retell"] == details
        assert saved["attempts"][0].get("deployment_check") == check
        assert run["grades"] == saved["grades"]
        assert all(
            v not in json.dumps(saved)
            for v in (
                "private",
                "ephemeral-ticket",
                "temporary-password",
                "temporary-user",
                "Bearer",
            )
        )
    finally:
        await studio.stop()


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        [],
        [{"urls": None}],
        [{**RELAY, "credential": "fixture-private"}],
        [{**RELAY, "username": ""}],
        [{**RELAY, "urls": "turn:turn.retellai.com:3478?transport=udp"}],
        [{**RELAY, "urls": "turns:turn.retellai.com.invalid:443"}],
        [{**RELAY, "urls": "turns:127.0.0.1:443"}],
        [{**RELAY, "urls": "turns:turn.retellai.com:443?transport=udp"}],
        [{**RELAY, "urls": "turns:turn.retellai.com@private.invalid:443"}],
    ],
)
async def test_retell_requires_authenticated_retell_tls_relay(api, invalid):
    call, requests, responses = api
    responses["/v3/create-web-call"]["ice_servers"] = invalid
    with pytest.raises(CallTransportError, match="relay") as failure:
        await call.create()
    assert "temporary" not in str(failure.value) and not call.socket_key
    assert failure.value.call_id == "call_demo"
    await call.close()
    assert requests[-1] == "/v2/stop-call/call_demo"


async def test_retell_hangup_reconciles_a_delayed_gateway_receipt(api):
    call, requests, responses = api
    await call.create()
    responses["/v2/stop-call/call_demo"] = httpx.Response(404)
    record = responses["/v2/get-call/call_demo"]
    record["call_status"] = "ongoing"

    async def finish():
        await asyncio.sleep(0.05)
        record.update(call_status="ended", call_cost={"combined_cost": 4.7416654})

    await asyncio.gather(call.close(), finish())
    assert (await call.details("call_demo"))["cost_usd"] == 0.047416654
    assert requests.count("/v2/stop-call/call_demo") == 1


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(401, text="private"),
        httpx.Response(200, content=b"broken"),
        httpx.Response(200, json=[]),
    ],
)
async def test_retell_no_automatic_retry_after_create_failure(api, reply):
    call, requests, responses = api
    responses["/v3/create-web-call"] = reply
    with pytest.raises(HostedTargetError, match="call logs") as err:
        await call.create()
    assert "private" not in str(err.value) and not call.call_id
    await call.close()
    assert requests.count("/v3/create-web-call") == 1 and requests[-1] == "/v3/create-web-call"


async def test_retell_clean_remote_end_drains_a_full_queue():
    pytest.importorskip("aiortc")
    from agent_studio.retell_audio import RetellAudio

    audio = RetellAudio(RELAY)
    try:
        while not audio.frames.full():
            audio.frames.put_nowait(b"frame")
        audio.finish(False)
        async with asyncio.timeout(1):
            assert len([packet async for packet in audio]) == audio.frames.maxsize
    finally:
        await audio.close()
