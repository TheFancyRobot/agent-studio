import asyncio
import base64
import math
import os
import wave
from array import array
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from agent_studio.adapters import adapters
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
                        assert events[0].data == {"source": "audio"}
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
    init(tmp_path)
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
    ],
)
async def test_sip_requires_pinned_active_call(case):
    attributes = {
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
        else:
            attributes["sip.callStatus"] = "hangup"
        handlers["participant_attributes_changed"](attributes, peer)

    local = SimpleNamespace(
        set_track_subscription_permissions=Mock(), publish_track=AsyncMock(side_effect=changed)
    )
    session = LiveKitAudio("agent", 16000, None if case == "ordinary target" else "test-call")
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
        if case in {"lost call", "new call"}:
            local.publish_track.assert_awaited_once()
            with pytest.raises(ConnectionError):
                await session.send(b"ab" * 160)
        else:
            local.publish_track.assert_not_awaited()
    finally:
        await session.close()


async def test_sip_single_attempt_and_no_call_metadata(settings, monkeypatch, tmp_path):
    monkeypatch.setenv("STUDIO_LIVEKIT_SIP_CALL_ID", "private-call")
    init(tmp_path)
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
        assert w.launch("confirm", "", "livekit-sip", False, "request") == [id]
        with pytest.raises(ValueError, match="one scenario"):
            w.launch("confirm", "", "livekit-sip", False, None)
        run = w.get(id)
        assert run["mode"] == "telephony" and "private-call" not in repr(run)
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
