import asyncio
import base64
import json
import math
import os
import time
import wave
from array import array
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from agent_studio.adapters import adapters
from agent_studio.api import create_app
from agent_studio.voice_worker import PcmCall, VoiceProcess
from agent_studio.workspace import Workspace, init

pytest.importorskip("pipecat")
rtc = pytest.importorskip("livekit.rtc")
from agent_studio.livekit_audio import MIC, LiveKitAudio


@pytest.fixture
def settings(monkeypatch):
    for key in list(os.environ):
        if key.startswith("STUDIO_") and not key.startswith("STUDIO_TEST_LIVEKIT_"):
            monkeypatch.delenv(key)
    for field, value in {
        "TTS_URL": "http://127.0.0.1:10000",
        "TTS_MODEL": "synth",
        "TTS_VOICE": "fixture",
        "STT_URL": "http://127.0.0.1:10001",
        "STT_MODEL": "listen",
        "LIVEKIT_URL": "ws://127.0.0.1:19780",
        "LIVEKIT_AGENT": "agent",
        "LIVEKIT_TOKEN": "mock.eyJzdWIiOiJjYWxsZXIifQ.token",
    }.items():
        monkeypatch.setenv("STUDIO_" + field, value)


def tone(hz):
    return array(
        "h", (round(9000 * math.sin(2 * math.pi * hz * i / 16000)) for i in range(8000))
    ).tobytes()


@pytest.mark.skipif(
    not os.getenv("STUDIO_TEST_LIVEKIT_CALLER"), reason="needs local LiveKit server"
)
@pytest.mark.parametrize("mute", [False, True])
async def test_room_round_trip(settings, monkeypatch, mute):
    recognized = asyncio.Event()

    async def recognize(reader, writer):
        recognized.set()
        headers = await reader.readuntil(b"\r\n\r\n")
        count = int(headers.lower().split(b"content-length: ")[1].split(b"\r")[0])
        data = await reader.readexactly(count)
        with wave.open(BytesIO(data[data.index(b"RIFF") :]), "rb") as wav:
            assert wav.getframerate() == 16000
            heard = array("h", wav.readframes(wav.getnframes()))
            assert max(heard) > 1000 and len(heard) > 3200
        writer.write(b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n{"text":"Friday"}')
        await writer.drain()
        writer.close()

    room = rtc.Room()
    source = rtc.AudioSource(16000, 1)
    caller = asyncio.get_running_loop().create_future()
    room.on(
        "track_subscribed",
        lambda track, *_: caller.set_result(
            rtc.AudioStream(track, sample_rate=16000, num_channels=1)
        ),
    )
    try:
        async with (
            asyncio.timeout(35),
            await asyncio.start_server(recognize, "127.0.0.1", 0) as http,
        ):
            await room.connect(
                os.environ["STUDIO_LIVEKIT_URL"], os.environ["STUDIO_TEST_LIVEKIT_AGENT"]
            )
            track = rtc.LocalAudioTrack.create_audio_track("agent", source)
            await room.local_participant.publish_track(track, rtc.TrackPublishOptions(source=MIC))
            monkeypatch.setenv("STUDIO_LIVEKIT_TOKEN", os.environ["STUDIO_TEST_LIVEKIT_CALLER"])
            target = "livekit"
            if os.getenv("STUDIO_TEST_LIVEKIT_SIP") == "1":
                monkeypatch.setenv("STUDIO_LIVEKIT_SIP_CALL_ID", "test-call")
                target = "livekit-sip"
            monkeypatch.setenv(
                "STUDIO_STT_URL", f"http://127.0.0.1:{http.sockets[0].getsockname()[1]}"
            )
            registry, speech = adapters()
            session = registry[target].factory()
            session.speech_env = speech[target]["stt"]["default"].environment("STT")
            try:
                await session.start()
                stream = await caller

                async def reply():
                    async for packet in stream:
                        if max(packet.frame.data) > 1000:
                            break
                    else:
                        pytest.fail("Caller never spoke")
                    await asyncio.sleep(0.55)
                    await source.capture_frame(
                        rtc.AudioFrame(tone(880) + bytes(16000), 16000, 1, 16000)
                    )
                    if mute:
                        await asyncio.sleep(0.25)
                        track.mute()
                    await source.wait_for_playout()

                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(reply())
                    clip = {"pcm": base64.b64encode(tone(440)).decode()}
                    if mute:
                        with pytest.raises(ConnectionError):
                            await anext(session.turn(clip))
                        assert not recognized.is_set()
                    else:
                        events = [e async for e in session.turn(clip)]
                        assert [event.text for event in events] == ["Friday"]
                        assert events[0].data["source"] == "audio"
                        assert events[0].data["voice_timing"]["definition"] == "pcm-observed-v1"
            finally:
                await session.close()
    finally:
        if caller.done() and not caller.cancelled():
            await caller.result().aclose()
        await source.aclose()
        await room.disconnect()


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("URL", "ws://untrusted.example"),
        ("URL", "wss://server.example?token=secret"),
        ("URL", "wss://server.example/room"),
        ("URL", "ws://localhost\n"),
        ("SIP_CALL_ID", ""),
        ("TOKEN", ""),
        ("TOKEN", "private-api-secret"),
        ("TOKEN", "a.b.c\n"),
        ("AGENT", ""),
        ("AGENT", "agent\nid"),
        ("GREETING", "yes"),
    ],
)
def test_invalid_room(settings, monkeypatch, field, bad):
    monkeypatch.setenv("STUDIO_LIVEKIT_" + field, bad)
    with pytest.raises(ValueError):
        adapters()


async def test_one_participant_at_a_time(settings, monkeypatch, tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    active = []

    async def attempt(run, scenario):
        active.append(run["id"])
        assert len(active) == 1
        await asyncio.sleep(0.03)
        active.remove(run["id"])
        run["attempts"].append({"events": [], "execution": "completed"})

    monkeypatch.setattr(w, "attempt", attempt)
    try:
        assert "mock.eyJzdWIiOiJjYWxsZXIifQ.token" not in repr(w.project())
        ids = w.launch("booking", "", "livekit", False, None)
        assert len(ids) == 2
        await asyncio.gather(*w.jobs.values())
        for id in ids:
            run = w.get(id)
            assert run["execution"] == "completed"
            assert run["tool_policy"] == "external" and not run["tools_visible"]
            assert "mock.eyJzdWIiOiJjYWxsZXIifQ.token" not in repr(run)
    finally:
        await w.stop()


@pytest.mark.parametrize(
    "unexpected",
    [
        "already there",
        "late arrival",
        "duplicate mic",
        "disconnect",
        "reconnect",
        "unsubscribe",
        "wrong track",
        "muted",
        "removed",
        "caller removed",
        "starts muted",
    ],
)
async def test_only_intended_participant(settings, monkeypatch, unexpected):
    mic = SimpleNamespace(
        source=MIC,
        kind=rtc.TrackKind.KIND_AUDIO,
        sid="mic",
        muted=unexpected == "starts muted",
        set_subscribed=Mock(),
    )
    screen = SimpleNamespace(
        source=rtc.TrackSource.SOURCE_SCREENSHARE_AUDIO,
        kind=rtc.TrackKind.KIND_AUDIO,
        set_subscribed=Mock(),
    )
    peer = SimpleNamespace(
        identity="agent",
        kind=rtc.ParticipantKind.PARTICIPANT_KIND_AGENT,
        track_publications={"mic": mic, "screen": screen},
    )
    stranger = SimpleNamespace(identity="stranger")
    session = LiveKitAudio("agent", 16000)
    local = SimpleNamespace(set_track_subscription_permissions=Mock(), publish_track=AsyncMock())
    handlers = {}
    room = session.room = SimpleNamespace(
        on=lambda name, fn: handlers.update({name: fn}),
        connect=AsyncMock(),
        disconnect=AsyncMock(),
        remote_participants={"agent": peer},
        local_participant=local,
    )
    if unexpected == "already there":
        room.remote_participants["stranger"] = stranger
    else:

        async def publish(track, options):
            assert options.source == MIC
            options = local.set_track_subscription_permissions.call_args.kwargs
            assert not options["allow_all_participants"]
            assert [p.participant_identity for p in options["participant_permissions"]] == ["agent"]
            handlers["track_muted"](peer, screen)
            session.check()
            if unexpected == "muted":
                handlers["track_muted"](peer, mic)
            elif unexpected == "removed":
                handlers["track_unpublished"](mic, peer)
            elif unexpected == "caller removed":
                handlers["local_track_unpublished"](track)
            elif unexpected == "late arrival":
                handlers["participant_connected"](stranger)
            elif unexpected == "duplicate mic":
                handlers["track_published"](
                    SimpleNamespace(source=MIC, kind=mic.kind, sid="second", muted=False), peer
                )
            elif unexpected == "wrong track":
                handlers["track_subscribed"](None, mic, stranger)
            else:
                handlers[
                    {
                        "disconnect": "disconnected",
                        "reconnect": "reconnecting",
                        "unsubscribe": "track_unsubscribed",
                    }[unexpected]
                ]()

        local.publish_track.side_effect = publish
    try:
        with pytest.raises(ConnectionError):
            await session.start("ws://localhost", "token")
        assert not room.connect.call_args.kwargs["options"].auto_subscribe
        screen.set_subscribed.assert_not_called()
        if unexpected in {"already there", "starts muted"}:
            local.publish_track.assert_not_awaited()
        else:
            mic.set_subscribed.assert_called_once_with(True)
            with pytest.raises(ConnectionError):
                await session.send(b"xy" * 160)
    finally:
        await session.close()
    room.disconnect.assert_awaited_once()


async def test_close_attempts_disconnect_after_cleanup_failure():
    session = LiveKitAudio("agent", 16000)
    await session.source.aclose()
    session.source = SimpleNamespace(aclose=AsyncMock(side_effect=OSError))
    session.room = SimpleNamespace(disconnect=AsyncMock())
    with pytest.raises(OSError):
        await session.close()
    session.room.disconnect.assert_awaited_once()


@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "standard",
        "wrong call",
        "ringing",
        "dialing",
        "automation",
        "hangup",
        "lost call",
        "new call",
        "ordinary target",
        "missing carrier",
        "changed carrier",
    ],
)
async def test_sip_requires_pinned_active_call(case):
    required = {"studio.telnyxCallLegId": "pinned"} if "carrier" in case else {}
    attributes = {
        **(required if case != "missing carrier" else {}),
        "sip.callID": "other" if case == "wrong call" else "test-call",
        "sip.callStatus": case
        if case in {"ringing", "dialing", "automation", "hangup"}
        else "active",
    }
    peer = SimpleNamespace(
        identity="agent",
        kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD
        if case == "standard"
        else rtc.ParticipantKind.PARTICIPANT_KIND_SIP,
        attributes=attributes,
        track_publications={},
    )
    handlers = {}

    async def changed(track, options):
        if case == "new call":
            attributes["sip.callID"] = "another"
        elif case == "changed carrier":
            attributes["studio.telnyxCallLegId"] = "another"
        else:
            attributes["sip.callStatus"] = "hangup"
        handlers["participant_attributes_changed"](attributes, peer)

    local = SimpleNamespace(
        set_track_subscription_permissions=Mock(), publish_track=AsyncMock(side_effect=changed)
    )
    session = LiveKitAudio(
        "agent", 16000, None if case == "ordinary target" else "test-call", required
    )
    session.room = SimpleNamespace(
        on=lambda event, fn: handlers.update({event: fn}),
        connect=AsyncMock(),
        disconnect=AsyncMock(),
        remote_participants={} if case == "absent" else {"agent": peer},
        local_participant=local,
    )
    try:
        with pytest.raises(ConnectionError):
            await session.start("ws://localhost", "token")
        if case in {"lost call", "new call", "changed carrier"}:
            local.publish_track.assert_awaited_once()
            with pytest.raises(ConnectionError):
                await session.send(b"ab" * 160)
        else:
            local.publish_track.assert_not_awaited()
    finally:
        await session.close()


async def test_sip_single_attempt_and_no_call_metadata(settings, monkeypatch, tmp_path):
    monkeypatch.setenv("STUDIO_LIVEKIT_SIP_CALL_ID", "private-call")
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        assert "livekit" not in w.registry
        assert "private-call" not in repr(w.project())
        with pytest.raises(ValueError, match="one scenario"):
            w.launch("booking", "", "livekit-sip", False, None)
        definition = w.project()["definition"]
        definition["scenarios"][1]["repeats"] = 2
        w.save(w.project()["revision"], None, definition)
        with pytest.raises(ValueError, match="one scenario"):
            w.launch("confirm", "", "livekit-sip", False, None)
        definition["scenarios"][1]["repeats"] = 1
        w.save(w.project()["revision"], None, definition)
        (id,) = w.launch("confirm", "", "livekit-sip", False, "request")
        assert (
            "Wait for the current run or evaluation"
            in w.project()["targets"]["livekit-sip"]["launch_issue"]
        )
        assert w.launch("confirm", "", "livekit-sip", False, "request") == [id]
        with pytest.raises(ValueError, match="one scenario"):
            w.launch("confirm", "", "livekit-sip", False, None)
        run = w.get(id)
        assert run["mode"] == "telephony" and "private-call" not in repr(run)
        w.jobs[id].cancel()
        await asyncio.gather(w.jobs[id], return_exceptions=True)
        assert "SIP call may still be active" in w.get(id)["error"]
        assert "launch_issue" not in w.project()["targets"]["livekit-sip"]
    finally:
        await w.stop()


@pytest.mark.parametrize(
    "claims", [b'{"sub":"agent"}', b"{}", b'{"sub":1}', b'{"sub":""}', b"null", b"not-json"]
)
def test_token_must_not_evict_agent(settings, monkeypatch, claims):
    payload = base64.urlsafe_b64encode(claims).decode().rstrip("=")
    monkeypatch.setenv("STUDIO_LIVEKIT_TOKEN", f"mock.{payload}.token")
    with pytest.raises(ValueError, match="distinct participant identity"):
        adapters()


def token(**claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"mock.{payload}.token"


@pytest.fixture
def hangup(settings, monkeypatch):
    monkeypatch.setenv("STUDIO_LIVEKIT_SIP_CALL_ID", "private-call")
    monkeypatch.setenv(
        "STUDIO_LIVEKIT_TOKEN",
        token(sub="caller", video={"room": "private-room", "roomJoin": True}),
    )
    admin = token(exp=int(time.time()) + 300, video={"room": "private-room", "roomAdmin": True})
    monkeypatch.setenv("STUDIO_LIVEKIT_SIP_HANGUP_TOKEN", admin)
    return admin


@pytest.mark.parametrize("confirmed", [True, False, None])
async def test_cancel_sip_during_worker_exit(hangup, tmp_path, monkeypatch, confirmed):
    from agent_studio.sdk import Event
    from agent_studio.sip import SipHangup
    from agent_studio.verification import outcome

    closing, exit_worker = asyncio.Event(), asyncio.Event()

    async def wait():
        closing.set()
        await exit_worker.wait()
        worker.returncode = 0

    worker = SimpleNamespace(stdin=Mock(), wait=wait, returncode=None, kill=Mock())

    async def start(self):
        self.process = worker
        self.sip_sid = "connected"
        if confirmed is False:
            close = os.close

            def close_with_error(fd):
                close(fd)
                if fd == self.record_fd:
                    monkeypatch.setattr(os, "close", close)
                    raise OSError("private")

            monkeypatch.setattr(os, "close", close_with_error)

    async def turn(self, text):
        yield Event(kind="agent", text="Thursday at 10")

    disconnect = AsyncMock(return_value=confirmed)
    if confirmed is None:
        disconnect.side_effect = RuntimeError("private")
    monkeypatch.setattr(VoiceProcess, "start", start)
    monkeypatch.setattr(PcmCall, "turn", turn)
    monkeypatch.setattr(SipHangup, "disconnect", disconnect)
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        async with asyncio.timeout(5):
            (id,) = w.launch("confirm", "", "livekit-sip", False, None, record=True)
            job = w.jobs[id]
            await closing.wait()
            w.cancel(id)
            await asyncio.sleep(0)
            exit_worker.set()
            await job
        run = w.get(id)
        assert run["execution"] == run["attempts"][0]["execution"] == "cancelled"
        assert run["attempts"][0]["recording"] == "unavailable"
        assert run["verdict"] == "pass" and outcome(run) == "incomplete"
        assert run["grades"][0]["attempts"][0]["checks"][0]["evidence"] == [2]
        disconnect.assert_awaited_once()
        assert disconnect.await_args.args[0] == "connected"
        worker.kill.assert_not_called()
        assert bool(run.get("sip_disconnected")) is bool(confirmed)
        assert ("SIP call may still be active" in run.get("error", "")) is not bool(confirmed)
        if confirmed is None:
            assert run["attempts"][0]["cleanup_error"] == "RuntimeError"
            assert "private" not in repr(run)
        if confirmed is False:
            assert run["attempts"][0]["cleanup_error"] == "OSError"
    finally:
        exit_worker.set()
        await w.stop()


async def test_queued_sip_discloses_hangup_before_connecting(hangup, tmp_path, monkeypatch):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    start = AsyncMock()
    monkeypatch.setattr(PcmCall, "start", start)
    try:
        (id,) = w.launch("confirm", "", "livekit-sip", False, None)
        queued = w.snapshot(id)
        assert queued["execution"] == "queued" and queued["sip_hangup_on_cancel"] is True
        w.cancel(id)
        await asyncio.gather(w.jobs[id], return_exceptions=True)
        start.assert_not_awaited()
        assert "SIP call may still be active" in w.get(id)["error"]
    finally:
        await w.stop()


@pytest.mark.parametrize("deny_delete", [False, True])
@pytest.mark.parametrize(
    "case",
    ["cancel", "no permission", "end", "during setup", "shutdown", "lost response", "double"],
)
async def test_cancel_sip_run(hangup, monkeypatch, tmp_path, case, caplog, deny_delete):
    if case == "no permission":
        monkeypatch.delenv("STUDIO_LIVEKIT_SIP_HANGUP_TOKEN")
    started = asyncio.Event()
    removing, release = asyncio.Event(), asyncio.Event()
    requests = []

    async def start(self):
        assert hangup not in repr(self.socket_settings) + repr(self.speech_env)
        if case == "during setup":
            started.set()
            await asyncio.Future()
        self.sip_sid = "private-session"

    async def wait_input(self, queue):
        started.set()
        return await queue.get()

    async def respond(self, request):
        method = request.url.path.split("/")[-1]
        assert str(request.url) == f"http://127.0.0.1:19780/twirp/livekit.RoomService/{method}"
        assert request.headers["authorization"] == "Bearer " + hangup
        body = json.loads(request.content)
        requests.append(method)
        if method == "RemoveParticipant":
            assert body == {"room": "private-room", "identity": "agent"}
            if case == "lost response":
                raise httpx.ReadTimeout("private-session")
            if case == "double":
                removing.set()
                await release.wait()
            return httpx.Response(200, json={})
        assert body == {"room": "private-room"}
        peer = {
            "identity": "agent",
            "sid": "private-session",
            "kind": "SIP",
            "state": "ACTIVE",
            "attributes": {"sip.callID": "private-call", "sip.callStatus": "active"},
        }
        return httpx.Response(200, json={"participants": [peer] if len(requests) == 1 else []})

    monkeypatch.setattr(VoiceProcess, "start", start)
    monkeypatch.setattr(PcmCall, "wait_input", wait_input)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    init(tmp_path, examples=True, plaintext=deny_delete)
    app = create_app(tmp_path)
    async with (
        asyncio.timeout(5),
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://localhost") as c,
    ):
        params = {"selection": "confirm", "target": "livekit-sip", "manual": True, "record": True}
        (id,) = (await c.post("/api/runs", json=params)).json()["ids"]
        path = "/api/runs/" + id
        await started.wait()
        if deny_delete:
            partial = tmp_path / ".agent-studio" / f"{id}-1.wav"
            unlink = type(partial).unlink

            def deny_partial(file, **kwargs):
                if file == partial:
                    raise PermissionError("private-session")
                return unlink(file, **kwargs)

            monkeypatch.setattr(type(partial), "unlink", deny_partial)
        assert bool((await c.get(path)).json().get("sip_hangup_on_cancel")) == (
            case != "no permission"
        )
        if case == "end":
            assert (await c.post(path + "/turn", json={"text": None})).is_success
        elif case != "shutdown":
            assert (await c.post(path + "/cancel", json={})).is_success
            if case == "double":
                await removing.wait()
                assert (await c.post(path + "/cancel", json={})).is_success
                release.set()
        if case != "shutdown":
            while (await c.get(path)).json()["busy"]:
                await asyncio.sleep(0.01)
    w = Workspace(tmp_path)
    try:
        run = w.get(id)
        assert run["execution"] == "cancelled" and run["verdict"] == "inconclusive"
        assert run["attempts"][0]["recording"] == "unavailable"
        if deny_delete:
            assert partial.exists()
            assert f".agent-studio/{partial.name}" in run["attempts"][0]["recording_error"]
            with pytest.raises(ValueError, match="unavailable"):
                w.recording(id, 1)
        if case in {"cancel", "double"}:
            assert requests == ["ListParticipants", "RemoveParticipant", "ListParticipants"]
            assert run["sip_disconnected"] is True and "error" not in run
        else:
            assert requests == (
                ["ListParticipants", "RemoveParticipant"] if case == "lost response" else []
            )
            assert not run.get("sip_disconnected")
            assert "SIP call may still be active" in run["error"]
        for secret in [hangup, "private-session", "private-call", "private-room"]:
            assert secret not in repr(run) + repr(w.project()) + caplog.text
    finally:
        await w.stop()


@pytest.mark.parametrize(
    "case", ["wrong room", "caller admin", "join", "expired", "broad", "dial", "no call", "invalid"]
)
def test_hangup_requires_dedicated_grant(hangup, monkeypatch, case):
    room = "private-room"
    grant = {"room": room, "roomAdmin": True}
    claims = {"exp": int(time.time()) + 300, "video": grant}
    if case == "wrong room":
        grant["room"] = "elsewhere"
    if case == "caller admin":
        monkeypatch.setenv(
            "STUDIO_LIVEKIT_TOKEN", token(sub="caller", video={**grant, "roomJoin": True})
        )
    if case == "join":
        grant["roomJoin"] = True
    if case == "expired":
        claims["exp"] = 1
    if case == "broad":
        grant["roomCreate"] = True
    if case == "dial":
        claims["sip"] = {"call": True}
    if case == "no call":
        monkeypatch.delenv("STUDIO_LIVEKIT_SIP_CALL_ID")
    value = "private-token" if case == "invalid" else token(**claims)
    monkeypatch.setenv("STUDIO_LIVEKIT_SIP_HANGUP_TOKEN", value)
    with pytest.raises(ValueError, match="SIP_HANGUP_TOKEN") as exc:
        adapters()
    assert value not in str(exc.value) and room not in str(exc.value)


@pytest.mark.parametrize(
    "case",
    [
        "identity",
        "sid",
        "kind",
        "state",
        "sip.callStatus",
        "sip.callID",
        "carrier",
        "other occupant",
        "redirect",
        "forbidden",
        "malformed",
        "oversize",
        "missing proof",
        "delayed",
        "still active",
    ],
)
async def test_hangup_only_removes_the_original_leg(hangup, monkeypatch, case):
    monkeypatch.setenv("STUDIO_LIVEKIT_URL", "wss://livekit.example/")
    session = adapters()[0]["livekit-sip"].factory()
    session.socket_settings["carrier_attributes"] = {"carrier": "test-leg"}
    attrs = {"sip.callID": "private-call", "sip.callStatus": "active", "carrier": "test-leg"}
    peer = {
        "identity": "agent",
        "sid": "pin",
        "kind": "SIP",
        "state": "ACTIVE",
        "attributes": attrs,
    }
    if case in peer:
        peer[case] = "different"
    if case in attrs:
        attrs[case] = "different"
    methods = []

    async def respond(self, request):
        assert str(request.url).startswith("https://livekit.example/twirp/livekit.RoomService/")
        method = request.url.path.split("/")[-1]
        methods.append(method)
        if case == "redirect":
            return httpx.Response(307, headers={"location": "https://elsewhere.example/"})
        if case == "forbidden":
            return httpx.Response(403)
        if case == "oversize":
            return httpx.Response(200, json={"participants": [peer], "extra": "a" * 66000})
        if case == "malformed":
            return httpx.Response(200, json={"participants": None})
        if method == "RemoveParticipant" or case == "missing proof" and len(methods) > 2:
            return httpx.Response(200, json={})
        peers = [peer, {}] if case == "other occupant" else [peer]
        active = case == "still active" or len(methods) < 4
        return httpx.Response(200, json={"participants": peers if active else []})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    assert await session.sip_hangup.disconnect("pin", session.socket_settings) is (
        case == "delayed"
    )
    assert methods == {
        "missing proof": ["ListParticipants", "RemoveParticipant", "ListParticipants"],
        "still active": ["ListParticipants", "RemoveParticipant"] + ["ListParticipants"] * 5,
        "delayed": [
            "ListParticipants",
            "RemoveParticipant",
            "ListParticipants",
            "ListParticipants",
        ],
    }.get(case, ["ListParticipants"])


async def test_sip_worker_leaves_while_waiting_for_greeting(monkeypatch, capsys):
    from agent_studio import voice_worker
    from agent_studio.pcm import PcmSocket

    waiting = asyncio.Event()

    async def listen(self, *, greeting):
        assert greeting
        waiting.set()
        yield await asyncio.Future()

    room = SimpleNamespace(remote_participants={"agent": SimpleNamespace(sid="pin")})

    async def joined(self, url, key):
        self.room = room

    monkeypatch.setattr(LiveKitAudio, "start", joined)
    monkeypatch.setattr(LiveKitAudio, "close", AsyncMock())
    monkeypatch.setattr(PcmSocket, "listen", listen)
    config = {
        "pcm_rate": 16000,
        "socket_settings": {"type": "livekit", "sip_call": "call", "agent": "agent"},
        "expect_greeting": True,
        "url": "ws://localhost",
        "live": False,
        "record_path": None,
    }
    reader, writer = os.pipe()
    with os.fdopen(reader) as stdin, os.fdopen(writer, "w") as parent:
        monkeypatch.setattr(voice_worker, "sys", SimpleNamespace(stdin=stdin))
        print(json.dumps(config), file=parent, flush=True)
        async with asyncio.timeout(3):
            worker = asyncio.create_task(voice_worker.main())
            await waiting.wait()
            assert json.loads(capsys.readouterr().out) == {"sip_sid": "pin"}
            parent.close()
            with pytest.raises(asyncio.CancelledError):
                await worker
            LiveKitAudio.close.assert_awaited_once()


@pytest.fixture(params=["Twilio", "Telnyx"])
def carrier(settings, monkeypatch, request):
    monkeypatch.setenv("STUDIO_LIVEKIT_SIP_CALL_ID", "studio-call")
    if request.param == "Twilio":
        account, call, key = "AC" + "a" * 32, "CA" + "b" * 32, "SK" + "c" * 32
        config = {
            "TWILIO_ACCOUNT_SID": account,
            "TWILIO_CALL_SID": call,
            "TWILIO_API_KEY_SID": key,
            "TWILIO_API_KEY_SECRET": "private-key",
        }
        attrs = {"sip.twilio.accountSid": account, "sip.twilio.callSid": call}
        body = {"account_sid": account, "sid": call, "status": "in-progress", "to": "omit-number"}
        auth = "Basic " + base64.b64encode(f"{key}:private-key".encode()).decode()
        url = f"https://api.twilio.com/2010-04-01/Accounts/{account}/Calls/{call}.json"
    else:
        leg = "67b21c4a-1212-4400-abcd-8ef2abab0101"
        config = {
            "TELNYX_CALL_LEG_ID": leg,
            "TELNYX_CALL_CONTROL_ID": "v3:private-control",
            "TELNYX_API_KEY": "private-key",
        }
        attrs = {"studio.telnyxCallLegId": leg}
        body = {
            "data": {
                "call_control_id": "v3:private-control",
                "call_leg_id": leg,
                "is_alive": True,
                "record_type": "call",
            }
        }
        auth = "Bearer private-key"
        url = "https://api.telnyx.com/v2/calls/v3:private-control"
    for key, value in config.items():
        monkeypatch.setenv("STUDIO_" + key, value)
    return SimpleNamespace(
        name=request.param, body=body, url=url, auth=auth, attrs=attrs, config=config
    )


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "inactive",
        "wrong call",
        "wrong account",
        "redirect",
        "unauthorized",
        "outage",
        "timeout",
        "malformed",
        "large",
        "encoded",
    ],
)
async def test_carrier_before_room(carrier, monkeypatch, case, caplog):
    from agent_studio.providers import HostedTargetError

    reads = []

    async def respond(self, request):
        assert request.method == "GET" and str(request.url) == carrier.url
        assert request.headers["authorization"] == carrier.auth
        reads.append(True)
        if case == "timeout":
            raise httpx.ReadTimeout("private-key")
        if case == "redirect":
            return httpx.Response(302, headers={"location": "https://other.invalid"})
        if case == "outage":
            return httpx.Response(503, text="private-key")
        if case == "unauthorized":
            return httpx.Response(401, text="private-key")
        if case == "malformed":
            return httpx.Response(200, content=b"private-key")
        if case == "encoded":
            return httpx.Response(
                200, headers={"Content-Encoding": "br"}, stream=httpx.ByteStream(b"foo")
            )
        row = carrier.body.get("data", carrier.body)
        if case == "large":
            row["transcript"] = "a" * 70000
        if case == "inactive":
            row.update(status="completed", is_alive=1)
        if case == "wrong call":
            row.update(sid="other", call_leg_id="other")
        if case == "wrong account":
            row.update(account_sid="other", call_control_id="other")
        return httpx.Response(200, json=carrier.body)

    caplog.set_level("INFO")
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    start = AsyncMock()
    monkeypatch.setattr(VoiceProcess, "start", start)
    target = adapters()[0]["livekit-sip"]
    assert carrier.name in target.version and not reads
    session = target.factory()
    if case == "valid":
        await session.start()
        start.assert_awaited_once()
        assert session.socket_settings["carrier_attributes"] == carrier.attrs
    else:
        with pytest.raises(HostedTargetError, match=carrier.name):
            await session.start()
        start.assert_not_awaited()
    assert len(reads) == 1
    for private in ["private-key", "private-control", "omit-number"]:
        assert private not in caplog.text + repr(session.socket_settings) + repr(target)


@pytest.mark.parametrize("case", ["missing", "malformed", "mixed", "no sip"])
def test_carrier_never_silently_disabled(carrier, case, monkeypatch):
    key = "STUDIO_" + next(iter(carrier.config))
    if case == "missing":
        monkeypatch.delenv(key)
    if case == "malformed":
        monkeypatch.setenv(key, "../private-key")
    if case == "mixed":
        other = "TELNYX_API_KEY" if carrier.name == "Twilio" else "TWILIO_API_KEY_SECRET"
        monkeypatch.setenv("STUDIO_" + other, "private-key")
    if case == "no sip":
        monkeypatch.delenv("STUDIO_LIVEKIT_SIP_CALL_ID")
    with pytest.raises(ValueError, match="carrier") as error:
        adapters()
    assert "private-key" not in str(error.value)


async def test_carrier_outage_keeps_grade_separate(carrier, tmp_path, monkeypatch):
    async def offline(self, request):
        return httpx.Response(503, text="private-error")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", offline)
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        (id,) = w.launch("confirm", "", "livekit-sip", False, None)
        await w.jobs[id]
        run = w.get(id)
        assert run["execution"] == "error" and run["verdict"] == "inconclusive"
        assert carrier.name in run["error"]
        evidence = repr(w.project()) + repr(run)
        for secret in [*carrier.config.values(), "private-error", "studio-call"]:
            assert secret not in evidence
    finally:
        await w.stop()


@pytest.mark.parametrize("carrier", ["Twilio"], indirect=True)
@pytest.mark.parametrize(
    "case",
    [
        "confirmed",
        "delayed",
        "absent",
        "wrong trunk",
        "wrong account",
        "wrong call",
        "wrong direction",
        "unfinished",
        "no end",
        "bad time",
        "record timeout",
        "wrong initial trunk",
        "redirect",
        "denied",
        "malformed",
        "unconfirmed removal",
        "replaced",
        "conflicting account",
        "wrong owner",
    ],
)
async def test_elastic_cancel_checks_completed_leg(
    hangup, carrier, case, tmp_path, monkeypatch, caplog
):
    monkeypatch.setenv("STUDIO_LIVEKIT_URL", "wss://livekit.example")
    trunk = "TK" + "d" * 32
    monkeypatch.setenv("STUDIO_TWILIO_ELASTIC_TRUNK_SID", trunk)
    account = carrier.body["account_sid"]
    attrs = {
        "sip.callStatus": "active",
        "sip.callID": os.environ["STUDIO_LIVEKIT_SIP_CALL_ID"],
        "sip.twilio.callSid": carrier.body["sid"],
    }
    peer = {
        "identity": "agent",
        "kind": "SIP",
        "state": "ACTIVE",
        "sid": "pin",
        "attributes": attrs,
    }
    steps = []
    connected = asyncio.Event()

    async def start(self):
        assert self.socket_settings["twilio_elastic"]
        assert trunk not in repr(self.socket_settings)
        self.sip_sid = "pin"

    async def turn(self, text):
        connected.set()
        yield await asyncio.Future()

    async def respond(self, request):
        assert request.url.scheme == "https"
        if request.url.host == "trunking.twilio.com":
            assert request.method == "GET" and request.url.path == "/v1/Trunks/" + trunk
            assert request.headers["authorization"] == carrier.auth
            steps.append("trunk")
            return httpx.Response(
                200,
                json={
                    "sid": "other" if case == "wrong initial trunk" else trunk,
                    "account_sid": "other" if case == "wrong owner" else account,
                },
            )
        if request.url.host == "api.twilio.com":
            assert request.method == "GET" and str(request.url) == carrier.url
            assert request.headers["authorization"] == carrier.auth
            steps.append("record")
            if case == "record timeout":
                raise httpx.ReadTimeout("not available")
            if case == "absent" or case == "delayed" and steps.count("record") == 1:
                return httpx.Response(404)
            if case == "redirect":
                return httpx.Response(302, headers={"location": "https://elsewhere.example/"})
            if case == "denied":
                return httpx.Response(401)
            if case == "malformed":
                return httpx.Response(200, content=b"private-key")
            body = dict(
                carrier.body,
                status="completed",
                trunk_sid=trunk,
                direction="trunking-terminating",
                end_time="unknown" if case == "bad time" else "Tue, 29 Dec 2026 06:00:00 +0000",
            )
            for why, field in [
                ("wrong trunk", "trunk_sid"),
                ("wrong call", "sid"),
                ("wrong account", "account_sid"),
                ("wrong direction", "direction"),
                ("unfinished", "status"),
                ("no end", "end_time"),
            ]:
                if case == why:
                    body[field] = None
            return httpx.Response(200, json=body)
        assert request.method == "POST" and request.url.host == "livekit.example"
        method = request.url.path.rsplit("/", 1)[1]
        steps.append(method)
        if method == "RemoveParticipant":
            return httpx.Response(503 if case == "unconfirmed removal" else 200, json={})
        assert method == "ListParticipants"
        return httpx.Response(
            200, json={"participants": [peer] if "RemoveParticipant" not in steps else []}
        )

    caplog.set_level("INFO")
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    monkeypatch.setattr(VoiceProcess, "start", start)
    monkeypatch.setattr(PcmCall, "turn", turn)
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        assert "Twilio Elastic SIP" in w.project()["targets"]["livekit-sip"]["version"]
        (id,) = w.launch("confirm", "", "livekit-sip", False, "one")
        job = w.jobs[id]
        async with asyncio.timeout(6):
            if case not in ("wrong owner", "wrong initial trunk"):
                await connected.wait()
                if case == "replaced":
                    attrs["sip.twilio.callSid"] = "other"
                if case == "conflicting account":
                    attrs["sip.twilio.accountSid"] = "other"
                w.cancel(id)
            await job
        run = w.get(id)
        assert run["verdict"] == "inconclusive"
        assert steps[0] == "trunk"
        if case in ("wrong owner", "wrong initial trunk"):
            assert steps == ["trunk"] and run["execution"] == "error"
        else:
            assert run["execution"] == "cancelled"
            if case in ("replaced", "conflicting account", "unconfirmed removal"):
                assert steps[:2] == ["trunk", "ListParticipants"]
                assert "record" not in steps and not run.get("sip_disconnected")
                assert "twilio_end_confirmed" not in run
                assert steps.count("RemoveParticipant") == int(case == "unconfirmed removal")
            else:
                assert steps[:4] == [
                    "trunk",
                    "ListParticipants",
                    "RemoveParticipant",
                    "ListParticipants",
                ]
                assert steps[4:] == ["record"] * {"absent": 3, "delayed": 2}.get(case, 1)
                assert run["sip_disconnected"]
                assert run["twilio_end_confirmed"] is (case in ("confirmed", "delayed"))
        for secret in [*carrier.config.values(), trunk, "omit-number", attrs["sip.callID"]]:
            assert secret not in repr(run) + repr(w.project()) + caplog.text
    finally:
        await w.stop()


@pytest.mark.parametrize("carrier", ["Twilio"], indirect=True)
async def test_shutdown_during_twilio_lookup_stays_unconfirmed(
    hangup, carrier, tmp_path, monkeypatch
):
    from agent_studio.carrier import Carrier
    from agent_studio.sip import SipHangup

    monkeypatch.setenv("STUDIO_TWILIO_ELASTIC_TRUNK_SID", "TK" + "d" * 32)
    connected, checking = asyncio.Event(), asyncio.Event()

    async def start(self):
        self.sip_sid = "pin"

    async def turn(self, text):
        connected.set()
        yield await asyncio.Future()

    async def confirmed_end(self):
        checking.set()
        await asyncio.Future()

    monkeypatch.setattr(PcmCall, "start", start)
    monkeypatch.setattr(PcmCall, "turn", turn)
    monkeypatch.setattr(SipHangup, "disconnect", AsyncMock(return_value=True))
    monkeypatch.setattr(Carrier, "confirmed_end", confirmed_end)
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        async with asyncio.timeout(5):
            (id,) = w.launch("confirm", "", "livekit-sip", False, None)
            await connected.wait()
            w.cancel(id)
            await checking.wait()
            await w.stop()
        w = Workspace(tmp_path)
        run = w.get(id)
        assert run["execution"] == "cancelled" and run["sip_disconnected"]
        assert run["twilio_end_confirmed"] is False
    finally:
        await w.stop()


@pytest.mark.parametrize("carrier", ["Twilio"], indirect=True)
async def test_elastic_account_is_optional_only_for_trunk_calls(carrier, monkeypatch):
    for value in ("", "not-a-trunk", "TK" + "b" * 31 + "/"):
        monkeypatch.setenv("STUDIO_TWILIO_ELASTIC_TRUNK_SID", value)
        with pytest.raises(ValueError, match="carrier"):
            adapters()
    for elastic in (False, True):
        audio = LiveKitAudio("agent", 16000, "studio-call", carrier.attrs, twilio_elastic=elastic)
        try:
            attrs = {"sip.callStatus": "active", "sip.callID": "studio-call", **carrier.attrs}
            peer = SimpleNamespace(
                identity="agent", kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP, attributes=attrs
            )
            assert audio.accepts(peer)
            attrs["sip.twilio.accountSid"] = "other"
            assert not audio.accepts(peer)
            del attrs["sip.twilio.accountSid"]
            assert audio.accepts(peer) is elastic
            del attrs["sip.twilio.callSid"]
            assert not audio.accepts(peer)
        finally:
            await audio.close()
