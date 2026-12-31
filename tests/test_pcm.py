import asyncio
import base64
import json
import os
import wave
from io import BytesIO

import pytest
from websockets.asyncio.server import serve

from agent_studio import deepgram
from agent_studio.adapters import adapters
from agent_studio.providers import VAPI_RATE
from agent_studio.voice_worker import VapiCall

pytest.importorskip("pipecat")
from agent_studio import pcm


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for key in list(os.environ):
        if key.startswith("STUDIO_"):
            monkeypatch.delenv(key)
    for field, value in {
        "TTS_URL": "http://127.0.0.1:10000",
        "TTS_MODEL": "synth",
        "TTS_VOICE": "fixture",
        "STT_URL": "http://127.0.0.1:10001",
        "STT_MODEL": "listen",
        "WEBSOCKET_URL": "ws://localhost:9090/audio",
        "WEBSOCKET_KEY": "fixture-secret",
    }.items():
        monkeypatch.setenv("STUDIO_" + field, value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("WEBSOCKET_RATE", "44100"),
        ("WEBSOCKET_GREETING", "yes"),
        ("WEBSOCKET_URL", "ws://example.org/agent"),
        ("WEBSOCKET_URL", "wss://example.org/agent?token=unsafe"),
        ("WEBSOCKET_KEY", "invalid\nheader"),
        ("TTS_URL", ""),
        ("STT_URL", ""),
    ],
)
def test_invalid_configuration(field, value, monkeypatch):
    monkeypatch.setenv("STUDIO_" + field, value)
    with pytest.raises(ValueError):
        adapters()


def test_endpoints_and_keys_are_isolated(monkeypatch):
    monkeypatch.setenv("STUDIO_PIPECAT_URL", "ws://localhost:19999/rtvi")
    registry, speech = adapters()
    assert registry["pipecat"].factory().url.endswith("/rtvi")
    raw = registry["websocket"]
    assert "fixture-secret" not in repr(raw)
    assert raw.tool_policy == "external" and not raw.tools_visible
    assert set(speech["websocket"]) == {"tts", "stt"}
    session = raw.factory()
    assert not session.expect_greeting and session.rate == 16000
    assert session.url == "ws://localhost:9090/audio" and session.socket_key == "fixture-secret"
    vapi = VapiCall(lambda: None)
    assert not vapi.socket_key and vapi.rate == VAPI_RATE == 24000


def test_acoustic_fixture_samples_are_repeatable_and_bounded():
    original = (b"\xff\x7f\x00\x80" * 160) + bytes(320)
    quiet = pcm.AcousticCondition(fixture="quiet")
    noise = pcm.AcousticCondition(fixture="noise", seed=17)
    narrow = pcm.AcousticCondition(fixture="narrowband")
    with pytest.raises(ValueError, match="Only the noise fixture takes a seed"):
        pcm.AcousticCondition(fixture="quiet", seed=17)
    transform = pcm.apply_acoustics
    assert transform(original, 8000, quiet) == original
    noisy = transform(original, 8000, noise)
    assert noisy == transform(original, 8000, noise)
    assert noisy != transform(original, 8000, noise.model_copy(update={"seed": 18}))
    assert noisy != original and len(noisy) == len(original)
    filtered = transform(original, 8000, narrow)
    assert filtered == transform(original, 8000, narrow)
    assert filtered != noisy and len(filtered) == len(original)


async def test_acoustic_launch_rejects_unsupported_targets_before_dispatch(tmp_path, monkeypatch):
    from agent_studio.workspace import Workspace, init

    monkeypatch.setenv("STUDIO_WEBSOCKET_URL", "wss://example.invalid/audio")
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        p = w.project()
        spec = p["definition"]["scenarios"][0]
        spec["acoustics"] = {"fixture": "noise", "seed": 19}
        w.save(p["revision"], None, p["definition"])
        for target in ("demo", "websocket"):
            with pytest.raises(ValueError, match="scripted local raw WebSocket"):
                w.launch(spec["id"], "", target, False, None)
        assert not w.jobs
        assert w.db.execute("SELECT count(*) FROM runs").fetchone()[0] == 0
    finally:
        await w.stop()


@pytest.mark.parametrize(
    ("rate", "chapters", "acoustics"),
    [
        (8000, True, None),
        (16000, True, None),
        (24000, True, None),
        (48000, True, None),
        (16000, False, None),
        (8000, True, {"fixture": "narrowband"}),
        (16000, True, {"fixture": "noise", "seed": 19}),
        (24000, True, {"fixture": "quiet"}),
        (48000, True, {"fixture": "noise", "seed": 23}),
    ],
)
async def test_pcm_rate_and_recording(rate, chapters, acoustics, tmp_path, monkeypatch):
    if not chapters:
        monkeypatch.setattr(pcm, "version", lambda _: "1.20.0")
    data = base64.b64encode((b"ab" * 8 + b"cd" * 8) * 100).decode()
    sent = []

    async def bot(ws):
        async for packet in ws:
            if any(packet):
                sent.append(packet)
            elif sent:
                await asyncio.sleep(0.25)
                await ws.send(json.dumps({"type": "transcript", "text": "incorrect"}))
                await ws.send(b"xy" * (rate // 10))
                await asyncio.sleep(0.05)
                await ws.send(bytes(rate // 25))
                break

    async def transcribe(audio):
        with wave.open(BytesIO(audio), "rb") as wav:
            assert wav.getframerate() == rate and wav.getnchannels() == 1
            assert wav.readframes(1) == b"xy"
        await asyncio.sleep(0.12)
        return "Friday"

    monkeypatch.setattr(pcm, "transcribe", transcribe)
    path = str(tmp_path / "recording.wav")
    async with serve(bot, "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        session = pcm.PcmSocket(url, False, path, rate, acoustics=acoustics)
        await session.start()
        try:
            events = [e async for e in session.turn({"pcm": data})]
        finally:
            await session.close()
    assert len(events) == 1 and events[0].text == "Friday"
    timing = events[0].data["voice_timing"]
    assert timing["definition"] == "pcm-observed-v1" and timing["clock"] == "worker-monotonic"
    assert 250 <= timing["caller_end_to_first_audio_ms"] <= 600
    assert 120 <= timing["recognition_ms"] <= 370
    assert timing["reply_packet_span_ms"] == 0
    assert list(map(len, sent)) == [rate * 2 // 50] * 5
    caller = b"".join(sent)
    fixture = pcm.AcousticCondition.model_validate(acoustics) if acoustics else None
    resampled = await pcm.caller_audio({"pcm": data}, rate)
    assert caller == pcm.apply_acoustics(resampled, rate, fixture)
    assert (caller == resampled) == (fixture is None or fixture.fixture == "quiet")
    offset = events[0].data.get("recording_offset_ms")
    with wave.open(path, "rb") as wav:
        assert wav.getframerate() == rate
        assert wav.getsampwidth() == 2 and wav.getnframes() > 0
        pcm_bytes = wav.readframes(wav.getnframes())
        end = 0
        for packet in sent:
            start = pcm_bytes.index(packet, end)
            # The recorder fills gaps between delayed packets with silence.
            assert start % 2 == 0 and not any(pcm_bytes[end:start])
            end = start + len(packet)
        reply = pcm_bytes.index(b"xy" * 16)
        assert reply % 2 == 0 and end <= reply and not any(pcm_bytes[end:reply])
        if chapters:
            frame = reply // 2
            assert abs(offset - frame * 1000 / rate) <= 40
        else:
            assert offset is None


async def test_recording_chapter_uses_the_recorders_timestamp_at_gap_boundary(
    tmp_path, monkeypatch
):
    path = tmp_path / "gap.wav"
    session = pcm.PcmSocket("ws://127.0.0.1", False, str(path), 16000)
    timestamps = iter((1.0, 1.22001))
    with monkeypatch.context() as patch:
        patch.setattr(pcm.time, "monotonic", lambda: next(timestamps))
        assert session.record_bot(b"ab" * 320) == 0
        chapter = session.record_bot(b"cd" * 320)
    assert await session.recorder.write(str(path))
    with wave.open(str(path), "rb") as wav:
        actual = wav.readframes(wav.getnframes()).index(b"cd" * 16) // 2
    assert chapter == round(actual * 1000 / 16000) == 220


def test_missing_voice_extra(monkeypatch):
    from importlib.metadata import PackageNotFoundError

    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr("agent_studio.adapters.version", missing)
    with pytest.raises(ValueError, match="voice extra"):
        adapters()


async def test_bearer_stays_on_configured_endpoint():
    from websockets.exceptions import InvalidStatus

    seen = []

    def redirect(ws, request):
        seen.append((request.path, request.headers.get("Authorization")))
        response = ws.respond(302, "redirect")
        response.headers["Location"] = "/other"
        return response

    async with serve(None, "127.0.0.1", 0, process_request=redirect) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/voice"
        session = pcm.PcmSocket(url, False, None, 16000, key="test-key")
        with pytest.raises(InvalidStatus):
            await session.start()
    assert seen == [("/voice", "Bearer test-key")]


@pytest.fixture
def agent(tmp_path, monkeypatch):
    config = {
        "type": "Settings",
        "audio": {
            "input": {"encoding": "linear16", "sample_rate": 16000},
            "output": {"encoding": "linear16", "sample_rate": 16000, "container": "none"},
        },
        "agent": {"greeting": "Welcome", "think": {"prompt": "private-prompt"}},
    }
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(config))
    monkeypatch.setenv("STUDIO_DEEPGRAM_AGENT_SETTINGS", str(path))
    monkeypatch.setenv("STUDIO_DEEPGRAM_AGENT_KEY", "agent-secret")
    return path, config


@pytest.mark.parametrize(
    "field,value", [("sample_rate", 8000), ("encoding", "mulaw"), ("container", "wav")]
)
def test_deepgram_rejects_incompatible_settings(agent, field, value):
    path, config = agent
    config["audio"]["output"][field] = value
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="linear16"):
        adapters()


def test_deepgram_operator_file_only(agent, monkeypatch):
    path, config = agent
    registry, _ = adapters()
    session = registry["deepgram"].factory()
    assert session.url == "wss://agent.deepgram.com/v1/agent/converse" and session.expect_greeting
    assert registry["websocket"].factory().socket_key == "fixture-secret"
    assert session.socket_key == "agent-secret"
    assert "agent-secret" not in repr(registry) and "private-prompt" not in repr(registry)
    del config["agent"]["greeting"]
    path.write_text(json.dumps(config))
    assert not adapters()[0]["deepgram"].factory().expect_greeting
    path.write_text("private-prompt")
    with pytest.raises(ValueError, match="Settings") as err:
        adapters()
    assert "private-prompt" not in str(err.value)
    monkeypatch.setenv("STUDIO_DEEPGRAM_AGENT_SETTINGS", "relative.json")
    with pytest.raises(ValueError, match="absolute"):
        adapters()


async def test_deepgram_voice_worker(agent, monkeypatch):
    _, config = agent
    observed = []

    async def recognize(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        count = int(headers.lower().split(b"content-length: ")[1].split(b"\r")[0])
        data = await reader.readexactly(count)
        phrase = "Welcome" if b"gg" * 30 in data else "Friday" if b"cc" * 30 in data else "Partial"
        writer.write(
            b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + json.dumps({"text": phrase}).encode()
        )
        await writer.drain()
        writer.close()

    async def bot(ws):
        observed.append(ws.request.headers["Authorization"])
        await ws.send('{"type":"Welcome","request_id":"local"}')
        observed.append(json.loads(await ws.recv()))
        await ws.send('{"type":"SettingsApplied"}')
        await ws.send(b"gg" * 1600)
        await ws.send('{"type":"AgentAudioDone"}')
        async for packet in ws:
            if not any(packet):
                break
            observed.append(len(packet))
        await ws.send('{"type":"ConversationText","role":"assistant","content":"false text"}')
        await ws.send(b"bb" * 1600)
        await asyncio.sleep(0.95)
        await ws.send(b"cc" * 1600)
        await ws.send('{"type":"AgentAudioDone"}')

    async with (
        serve(bot, "127.0.0.1", 0) as ws,
        await asyncio.start_server(recognize, "127.0.0.1", 0) as http,
    ):
        monkeypatch.setattr(
            deepgram, "ENDPOINT", f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}"
        )
        monkeypatch.setenv("STUDIO_STT_URL", f"http://127.0.0.1:{http.sockets[0].getsockname()[1]}")
        registry, speech = adapters()
        session = registry["deepgram"].factory()
        session.speech_env = speech["deepgram"]["stt"]["default"].environment("STT")
        try:
            async with asyncio.timeout(20):
                await session.start()
                assert session.greeting == "Welcome"
                clip = {"pcm": base64.b64encode(b"ab" * 1600).decode()}
                replies = [event async for event in session.turn(clip)]
                assert [event.text for event in replies] == ["Friday"]
                assert observed == ["Token agent-secret", config] + [640] * 5
        finally:
            await session.close()


@pytest.mark.parametrize(
    "response",
    [
        '{"type":"Error","description":"provider-secret"}',
        '{"type":"FunctionCallRequest","functions":[{"client_side":true}]}',
    ],
)
async def test_deepgram_idle_and_error_handling(agent, monkeypatch, response):
    _, config = agent
    observed = []
    monkeypatch.setattr(deepgram, "KEEPALIVE", 0.04)

    async def bot(ws):
        await ws.send('{"type":"Welcome"}')
        observed.append(json.loads(await ws.recv()))
        await ws.send('{"type":"SettingsApplied"}')
        observed.append(json.loads(await ws.recv()))
        await ws.send(response)

    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}", False, None, 16000, settings=config
        )
        try:
            await session.start()
            with pytest.raises(ConnectionError) as error:
                await asyncio.wait_for(session.reader, 2)
            assert "provider-secret" not in str(error.value)
            assert observed == [config, {"type": "KeepAlive"}]
        finally:
            await session.close()


async def test_deepgram_waits_for_welcome_before_sending_settings(agent):
    sent = []

    async def bot(ws):
        await ws.send('{"type":"Error","description":"secret"}')
        async for packet in ws:
            sent.append(packet)

    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}",
            False,
            None,
            16000,
            settings=agent[1],
        )
        try:
            with pytest.raises(ConnectionError, match="setup failed"):
                await session.start()
        finally:
            await session.close()
    assert sent == []


async def test_deepgram_function_request_during_final_transcription(agent, monkeypatch):
    transcribing = asyncio.Event()

    async def bot(ws):
        await ws.send('{"type":"Welcome"}')
        await ws.recv()
        await ws.send('{"type":"SettingsApplied"}')
        await ws.recv()
        await ws.send(b"xy" * 1600)
        await ws.send('{"type":"AgentAudioDone"}')
        await asyncio.wait_for(transcribing.wait(), 3)
        await ws.send('{"type":"FunctionCallRequest","functions":[{"client_side":true}]}')

    async def transcribe(audio):
        transcribing.set()
        done, _ = await asyncio.wait({session.reader}, timeout=2)
        assert done
        return "Friday"

    monkeypatch.setattr(pcm, "transcribe", transcribe)
    async with serve(bot, "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        session = pcm.PcmSocket(url, False, None, 16000, settings=agent[1])
        await session.start()
        try:
            turn = session.turn({"pcm": base64.b64encode(b"ab" * 320).decode()})
            with pytest.raises(ConnectionError, match="Client-side functions"):
                await asyncio.wait_for(anext(turn), 5)
        finally:
            await session.close()


@pytest.mark.parametrize("reply_frame", [1, 3])
async def test_reply_during_caller_send(monkeypatch, reply_frame):
    from unittest.mock import AsyncMock

    packets = asyncio.Queue()
    sent = 0

    class Socket:
        async def __aiter__(self):
            while (data := await packets.get()) is not None:
                yield data

        async def send(self, chunk):
            nonlocal sent
            sent += 1
            if sent == reply_frame:
                await packets.put(b"bb" * 320)
            if sent == 3:
                await packets.put(None)
            await asyncio.sleep(0)

    session = pcm.PcmSocket("ws://localhost", False, None, 16000)
    session.socket = Socket()
    session.reader = asyncio.create_task(session.receive())
    monkeypatch.setattr(pcm, "caller_audio", AsyncMock(return_value=b"aa" * 960))
    recognize = AsyncMock(return_value="Friday")
    monkeypatch.setattr(pcm, "transcribe", recognize)
    replies = [event.text async for event in session.turn("Confirm")]
    assert replies == ["Friday"] and sent == 3
    assert b"bb" * 320 in recognize.await_args.args[0]


async def test_deepgram_closing_without_completion_does_not_grade_partial_audio(agent, monkeypatch):
    from unittest.mock import AsyncMock

    async def bot(ws):
        await ws.send('{"type":"Welcome"}')
        await ws.recv()
        await ws.send('{"type":"SettingsApplied"}')
        await ws.recv()
        await ws.send(b"ab" * 1600)

    recognize = AsyncMock(return_value="Partial")
    monkeypatch.setattr(pcm, "transcribe", recognize)
    async with serve(bot, "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        session = pcm.PcmSocket(url, False, None, 16000, settings=agent[1])
        await session.start()
        try:
            turn = session.turn({"pcm": base64.b64encode(b"ab" * 320).decode()})
            with pytest.raises(ConnectionError, match="before completing"):
                await asyncio.wait_for(anext(turn), 5)
            recognize.assert_not_awaited()
        finally:
            await session.close()


@pytest.mark.parametrize("gap", [0.0, 0.3])
@pytest.mark.parametrize("tail", ["audio", "delayed", "marker", "cancelled"])
async def test_interrupted_deepgram_completion_does_not_end_new_reply(
    agent, monkeypatch, gap, tail
):
    from unittest.mock import AsyncMock

    silence_waiting = asyncio.Event()
    force_close_race = tail == "marker" and gap == 0

    async def bot(ws):
        await ws.send('{"type":"Welcome"}')
        await ws.recv()
        await ws.send('{"type":"SettingsApplied"}')
        async for packet in ws:
            if packet == b"aa" * 320:
                await ws.send(b"xx" * 320)
            if packet == b"bb" * 320:
                if force_close_race:
                    await silence_waiting.wait()
                if tail == "delayed":
                    await asyncio.sleep(0.3)
                if tail in ("audio", "delayed"):
                    await ws.send(b"xx" * 320)
                if tail != "cancelled":
                    await ws.send('{"type":"AgentAudioDone"}')
                await asyncio.sleep(gap)
                await ws.send(b"yy" * 320)
                await ws.send('{"type":"AgentAudioDone"}')
                if tail == "cancelled":
                    async for _ in ws:
                        pass
                return

    monkeypatch.setattr(pcm, "caller_audio", AsyncMock(side_effect=[b"bb" * 320, b"aa" * 320]))
    recognize = AsyncMock(return_value="Monday")
    monkeypatch.setattr(pcm, "transcribe", recognize)
    async with serve(bot, "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        session = pcm.PcmSocket(url, False, None, 16000, settings=agent[1])
        await session.start()
        if force_close_race:
            send_audio = session.send_audio

            async def close_before_silence(packet):
                if session.awaiting_old_end and not any(packet):
                    silence_waiting.set()
                    await session.socket.wait_closed()
                await send_audio(packet)

            monkeypatch.setattr(session, "send_audio", close_before_silence)
        try:
            async with asyncio.timeout(4):
                pair = {"text": "Friday", "interrupt": "Monday", "after_ms": 0}
                sent, reply = [event async for event in session.turn(pair)]
            assert sent.data["status"] == "sent"
            assert b"yy" * 320 in recognize.await_args.args[0]
            if gap and tail != "cancelled":
                assert reply.kind == "agent" and b"xx" * 320 not in recognize.await_args.args[0]
            else:
                assert reply.kind == "interruption" and reply.data["status"] == "ambiguous"
        finally:
            await session.close()


@pytest.mark.parametrize(
    ("option", "bad"), [("ID", "agent?other=1"), ("GREETING", "yes"), ("KEY", "bad\nheader")]
)
def test_elevenlabs_configuration(monkeypatch, option, bad):
    monkeypatch.setenv("STUDIO_ELEVENLABS_AGENT_ID", "agent_example")
    monkeypatch.setenv("STUDIO_ELEVENLABS_AGENT_" + option, bad)
    with pytest.raises(ValueError, match="ElevenLabs"):
        adapters()


async def test_elevenlabs_signed_address(monkeypatch):
    import httpx

    from agent_studio import elevenlabs

    agent = "agent_example"
    base = elevenlabs.ENDPOINT + "?agent_id=" + agent
    assert await elevenlabs.address(agent, "") == base
    calls = []

    async def sign(self, url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(200, json={"signed_url": signed}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", sign)
    signed = base + "&conversation_signature=private"
    assert await elevenlabs.address(agent, "secret") == signed
    assert calls == [
        (elevenlabs.SIGN, {"params": {"agent_id": agent}, "headers": {"xi-api-key": "secret"}})
    ]
    signed = base + "&version_id=other&conversation_signature=private"
    with pytest.raises(ConnectionError, match="authorization failed"):
        await elevenlabs.address(agent, "secret", version_id="expected")
    for signed in [
        "wss://example.org/?agent_id=agent_example&token=private",
        base.replace("example", "other") + "&token=private",
        base + "&agent_id=other&token=private",
        base + "&token=",
        base + "&token=private#fragment",
        base,
    ]:
        with pytest.raises(ConnectionError, match="authorization failed") as error:
            await elevenlabs.address(agent, "secret")
        assert "private" not in str(error.value)


def metadata(rate="pcm_16000"):
    return json.dumps(
        {
            "type": "conversation_initiation_metadata",
            "conversation_initiation_metadata_event": {
                "agent_output_audio_format": rate,
                "user_input_audio_format": "pcm_16000",
            },
        }
    )


def audio_event(number, pcm, **flags):
    return json.dumps(
        {
            "type": "audio",
            "audio_event": {
                "event_id": number,
                "audio_base_64": base64.b64encode(pcm).decode(),
                **flags,
            },
        }
    )


def response_complete(number):
    return json.dumps(
        {"type": "agent_response_complete", "agent_response_complete_event": {"event_id": number}}
    )


@pytest.mark.parametrize("private", [True, False])
async def test_elevenlabs_voice_worker(monkeypatch, private):
    import httpx

    from agent_studio import elevenlabs

    observed = []

    async def recognize(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        count = int(headers.lower().split(b"content-length: ")[1].split(b"\r")[0])
        data = await reader.readexactly(count)
        phrase = (
            "Welcome"
            if b"gg" * 30 in data
            else "Friday"
            if b"cc" * 30 in data and b"bb" * 30 not in data
            else "Unexpected"
        )
        writer.write(
            b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + json.dumps({"text": phrase}).encode()
        )
        await writer.drain()
        writer.close()

    async def bot(ws):
        observed.append(ws.request.path)
        assert "Authorization" not in ws.request.headers and "xi-api-key" not in ws.request.headers
        observed.append(json.loads(await ws.recv()))
        await ws.send('{"type":"ping","ping_event":{"event_id":3}}')
        observed.append(json.loads(await ws.recv()))
        await ws.send(metadata())
        if private:
            # Even a silent lead-in can need caller frames to advance playback.
            for chunk in (bytes(640), b"gg" * 1600):
                await ws.send(audio_event(0, chunk, is_final=False))
                for _ in range(3):
                    frame = json.loads(await asyncio.wait_for(ws.recv(), 2))["user_audio_chunk"]
                    assert base64.b64decode(frame) == bytes(640)
            await ws.send(response_complete(0))
        else:
            await ws.send(audio_event(0, b"gg" * 1600))
        heard = False
        async for packet in ws:
            chunk = base64.b64decode(json.loads(packet)["user_audio_chunk"], validate=True)
            if not any(chunk):
                if heard:
                    break
                continue
            heard = True
            observed.append(len(chunk))
        await ws.send(
            '{"type":"agent_response","agent_response_event":{"agent_response":"Thursday"}}'
        )
        await ws.send('{"type":"interruption","interruption_event":{"event_id":5}}')
        await ws.send(audio_event(5, b"bb" * 1600))
        await ws.send(audio_event(6, b"cc" * 1600))
        await ws.wait_closed()

    async with (
        serve(bot, "127.0.0.1", 0) as ws,
        await asyncio.start_server(recognize, "127.0.0.1", 0) as http,
    ):
        monkeypatch.setattr(
            elevenlabs, "ENDPOINT", f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}/conversation"
        )
        monkeypatch.setenv("STUDIO_ELEVENLABS_AGENT_ID", "agent_example")
        suffix = "&conversation_signature=temporary" if private else ""
        expected = "/conversation?agent_id=agent_example" + suffix
        if private:
            monkeypatch.setenv("STUDIO_ELEVENLABS_AGENT_KEY", "agent-secret")

            async def sign(self, url, **kwargs):
                assert url == elevenlabs.SIGN and kwargs["headers"] == {
                    "xi-api-key": "agent-secret"
                }
                return httpx.Response(
                    200,
                    json={"signed_url": elevenlabs.ENDPOINT + "?agent_id=agent_example" + suffix},
                    request=httpx.Request("GET", url),
                )

            monkeypatch.setattr(httpx.AsyncClient, "get", sign)
        monkeypatch.setenv("STUDIO_STT_URL", f"http://127.0.0.1:{http.sockets[0].getsockname()[1]}")
        registry, speech = adapters()
        target = registry["elevenlabs"]
        assert target.tool_policy == "external" and not target.tools_visible
        session = target.factory()
        session.speech_env = speech["elevenlabs"]["stt"]["default"].environment("STT")
        try:
            async with asyncio.timeout(20):
                await session.start()
                assert session.greeting == "Welcome"
                replies = [
                    e async for e in session.turn({"pcm": base64.b64encode(b"ab" * 1600).decode()})
                ]
                assert [event.text for event in replies] == ["Friday"]
                assert (
                    observed
                    == [
                        expected,
                        {"type": "conversation_initiation_client_data"},
                        {"type": "pong", "event_id": 3},
                    ]
                    + [640] * 5
                )
        finally:
            await session.close()


@pytest.mark.parametrize(
    "unexpected",
    [
        metadata("ulaw_8000"),
        '{"type":"client_tool_call"}',
        '{"type":"error"}',
        audio_event(1, b"bb" * 320),
    ],
)
async def test_elevenlabs_no_caller_audio_before_format_check(unexpected):
    received = []

    async def bot(ws):
        received.append(await ws.recv())
        await ws.send(unexpected)
        async for packet in ws:
            received.append(packet)

    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}", False, None, 16000, eleven=True
        )
        try:
            with pytest.raises(ConnectionError):
                await session.start()
        finally:
            await session.close()
    assert len(received) == 1


@pytest.mark.parametrize(
    "mode", ["buffered", "transcribing", "error", "partial", "gap", "approval", "queue", "complete"]
)
async def test_elevenlabs_grades_only_completed_current_audio(monkeypatch, mode):
    from unittest.mock import AsyncMock

    transcribing = asyncio.Event()
    released = asyncio.Event()

    async def recognize(wav):
        if b"cc" * 30 in wav:
            if mode in {"gap", "complete"}:
                assert b"bb" * 30 in wav
            else:
                assert b"bb" * 30 not in wav
            return "Replacement"
        transcribing.set()
        if mode == "transcribing":
            await asyncio.wait_for(released.wait(), 3)
        return "Stale fragment"

    async def bot(ws):
        await ws.recv()
        await ws.send(metadata())
        await ws.recv()
        if mode == "queue":
            await ws.send('{"type":"queue_status","queue_status_event":{"status":"waiting"}}')
            await ws.send(audio_event(7, b"bb" * 1600))
            return
        await ws.send(audio_event(7, b"bb" * 1600, is_final=mode == "transcribing"))
        if mode == "partial":
            return
        if mode == "error":
            await ws.send('{"type":"client_error","message":"private"}')
            return
        if mode == "approval":
            await ws.send('{"type":"mcp_tool_call","mcp_tool_call":{"state":"awaiting_approval"}}')
            return
        if mode == "complete":
            await ws.send(response_complete(6))  # Late greeting receipt cannot finish reply 7.
        if mode in {"gap", "complete"}:
            await asyncio.sleep(0.95)
        else:
            if mode == "transcribing":
                await asyncio.wait_for(transcribing.wait(), 3)
            await ws.send('{"type":"interruption","interruption_event":{"event_id":7}}')
        number = 7 if mode in {"gap", "complete"} else 8
        await ws.send(audio_event(number, b"cc" * 1600, is_final=mode != "complete"))
        if mode == "complete":
            await ws.send(response_complete(7))
        # Ensure the reader consumed both messages before releasing transcription.
        await ws.send('{"type":"ping","ping_event":{"event_id":11}}')
        async for raw in ws:
            if json.loads(raw).get("type") == "pong":
                released.set()
                break

    monkeypatch.setattr(pcm, "caller_audio", AsyncMock(return_value=b"ab" * 320))
    monkeypatch.setattr(pcm, "transcribe", recognize)
    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}", False, None, 16000, eleven=True
        )
        await session.start()
        try:
            turn = session.turn("Confirm")
            if mode == "queue":
                with pytest.raises(ConnectionError, match="queue"):
                    await asyncio.wait_for(anext(turn), 5)
                assert not transcribing.is_set()
            elif mode in {"error", "partial", "approval"}:
                expected = (
                    "before completing"
                    if mode == "partial"
                    else "Unsupported tool or voice call error"
                )
                with pytest.raises(ConnectionError, match=expected) as err:
                    await asyncio.wait_for(anext(turn), 5)
                assert "private" not in str(err.value)
            else:
                assert (await asyncio.wait_for(anext(turn), 5)).text == "Replacement"
        finally:
            await session.close()


async def test_elevenlabs_interruption_closes_live_window(monkeypatch):
    from unittest.mock import AsyncMock

    opened = asyncio.Event()

    async def bot(ws):
        await ws.recv()
        await ws.send(metadata())
        await ws.recv()
        await ws.send(audio_event(7, b"bb" * 1600))
        await opened.wait()
        await ws.send('{"type":"interruption","interruption_event":{"event_id":7}}')
        await ws.wait_closed()

    monkeypatch.setattr(pcm, "caller_audio", AsyncMock(return_value=b"ab" * 320))
    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}", True, None, 16000, eleven=True
        )
        await session.start()
        try:
            turn = session.turn("Confirm")
            window = await asyncio.wait_for(anext(turn), 3)
            assert window["window"]
            opened.set()
            assert await asyncio.wait_for(anext(turn), 3) == {"window": None}
            await session.interrupt(window)
            assert session.clip is None
        finally:
            opened.set()
            await session.close()


@pytest.mark.parametrize("outage", ["speech", "transcriptions"])
async def test_speech_service_outage_keeps_partial_results_private(
    tmp_path, monkeypatch, capfd, outage
):
    from agent_studio.workspace import Workspace, init

    requests = []

    async def speech(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        count = int(headers.lower().split(b"content-length: ")[1].split(b"\r")[0])
        await reader.readexactly(count)
        role = headers.split()[1].decode().rsplit("/", 1)[-1]
        requests.append(role)
        if role == outage:
            writer.write(b"HTTP/1.1 503 Unavailable\r\nConnection: close\r\n\r\nprivate-response")
        else:
            audio = BytesIO()
            with wave.open(audio, "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", "none"))
                wav.writeframes(b"xy" * 1600)
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + audio.getvalue())
        await writer.drain()
        writer.close()

    async def bot(socket):
        async for packet in socket:
            if any(packet):
                await socket.send('{"type":"transcript","text":"Thursday at 10 AM"}')
                await socket.send(b"ab" * 3200)
                await socket.wait_closed()
                break

    async with (
        serve(bot, "127.0.0.1", 0) as ws,
        await asyncio.start_server(speech, "127.0.0.1", 0) as http,
    ):
        monkeypatch.setenv(
            "STUDIO_WEBSOCKET_URL", f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}"
        )
        for role in ("STT", "TTS"):
            monkeypatch.setenv(
                f"STUDIO_{role}_URL",
                f"http://127.0.0.1:{http.sockets[0].getsockname()[1]}/private-route",
            )
            monkeypatch.setenv(f"STUDIO_{role}_KEY", "private-key")
        init(tmp_path, examples=True)
        studio = Workspace(tmp_path)
        try:
            (id,) = studio.launch("confirm", "", "websocket", False, None, record=True)
            await asyncio.wait_for(studio.jobs[id], timeout=30)
            run = studio.get(id)
            assert run["execution"] == "error" and run["verdict"] == "inconclusive"
            attempt = run["attempts"][0]
            assert attempt["recording"] == "unavailable"
            assert [e["kind"] for e in attempt["events"]] == ["caller"]
            if outage == "speech":
                assert "Caller synthesis failed" in run["error"] and requests == ["speech"]
            else:
                assert "Reply transcription failed" in run["error"] and requests == [
                    "speech",
                    "transcriptions",
                ]
            assert "private-" not in json.dumps(run) + capfd.readouterr().err
        finally:
            await studio.stop()
