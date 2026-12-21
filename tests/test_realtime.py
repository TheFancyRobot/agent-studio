import asyncio
import base64
import json
import os
from unittest.mock import AsyncMock

import pytest
from websockets.asyncio.server import serve

from agent_studio import realtime
from agent_studio.adapters import adapters

pytest.importorskip("pipecat")
from agent_studio import pcm


@pytest.fixture
def profile(tmp_path, monkeypatch):
    for variable in list(os.environ):
        if variable.startswith("STUDIO_"):
            monkeypatch.delenv(variable)
    path = tmp_path / "session.json"
    path.write_text(
        json.dumps(
            {"model": "gpt-realtime", "voice": "marin", "instructions": "Private instruction."}
        )
    )
    for name, value in {
        "OPENAI_REALTIME_SETTINGS": str(path),
        "OPENAI_REALTIME_KEY": "fixture",
        "STT_URL": "http://127.0.0.1:19025",
        "STT_MODEL": "speech",
        "TTS_URL": "http://127.0.0.1:19026",
        "TTS_MODEL": "speaker",
        "TTS_VOICE": "test",
    }.items():
        monkeypatch.setenv("STUDIO_" + name, value)
    return path


@pytest.mark.parametrize(
    "change",
    [
        {"model": "other?x"},
        {"voice": None},
        {"instructions": " "},
        {"tools": [{}]},
        {"endpoint": "wss://example.org"},
    ],
)
def test_realtime_operator_settings(profile, change):
    registry, speech = adapters()
    target = registry["openai-realtime"]
    assert target.mode == "audio" and not target.tools_visible
    assert "fixture" not in repr(target) and "Private" not in repr(target)
    assert set(speech["openai-realtime"]) == {"tts", "stt"}
    session = target.factory()
    assert session.url == "wss://api.openai.com/v1/realtime?model=gpt-realtime"
    assert session.socket_key == "fixture" and session.rate == 24000
    profile.write_text(json.dumps(json.loads(profile.read_text()) | change))
    with pytest.raises(ValueError, match="OpenAI Realtime") as err:
        adapters()
    assert "Private" not in str(err.value)


def test_realtime_settings_must_be_a_regular_file(profile, monkeypatch):
    def unexpected_read(*args, **kwargs):
        pytest.fail("Attempted to open a non-file")

    monkeypatch.setattr(type(profile), "open", unexpected_read)
    with pytest.raises(ValueError, match="instructions file"):
        realtime.settings(profile.parent, "fixture")


async def emit(ws, kind, **fields):
    await ws.send(json.dumps({"type": kind, **fields}))


async def configure(ws):
    assert ws.request.headers["Authorization"] == "Bearer fixture"
    await emit(ws, "session.created")
    await emit(ws, "conversation.created")
    data = json.loads(await ws.recv())
    assert data["type"] == "session.update"
    session = data["session"]
    assert session["audio"]["input"]["turn_detection"] is None
    assert session["audio"]["output"]["format"] == {"type": "audio/pcm", "rate": 24000}
    assert session["instructions"] == "Private instruction."
    await emit(ws, "session.updated", session=session)


async def input_turn(ws, identity):
    audio = bytearray()
    while (frame := json.loads(await ws.recv()))["type"] == "input_audio_buffer.append":
        audio.extend(base64.b64decode(frame["audio"], validate=True))
    assert len(audio) >= 4800 and frame["type"] == "input_audio_buffer.commit"
    assert json.loads(await ws.recv()) == {"type": "response.create"}
    await emit(ws, "response.created", response={"id": identity})


async def delta(ws, identity, pair):
    await emit(
        ws,
        "response.output_audio.delta",
        response_id=identity,
        item_id="msg-" + identity,
        content_index=0,
        delta=base64.b64encode(pair * 2400).decode(),
    )


async def finish(ws, identity, status="completed"):
    await emit(ws, "response.done", response={"id": identity, "status": status})


@pytest.mark.parametrize(
    "outcome", ["completed", "cancelled", "failed", "incomplete", "disconnect", "error", "wrong-id"]
)
async def test_realtime_requires_completed_response(profile, monkeypatch, outcome):
    async def bot(ws):
        await configure(ws)
        await input_turn(ws, "first")
        await delta(ws, "first", b"bb")
        await emit(ws, "response.output_audio.done", response_id="first")
        await emit(ws, "response.output_audio_transcript.done", transcript="Untrusted")
        if outcome == "completed":
            await asyncio.sleep(0.9)
            await finish(ws, "first")
        elif outcome == "error":
            await emit(ws, "error", error={"message": "private provider error"})
        elif outcome == "wrong-id":
            await finish(ws, "other")
        elif outcome != "disconnect":
            await finish(ws, "first", outcome)

    recognize = AsyncMock(return_value="Friday")
    monkeypatch.setattr(pcm, "transcribe", recognize)
    monkeypatch.setattr(pcm, "caller_audio", AsyncMock(return_value=b"ab" * 240))
    _, config = realtime.settings(profile, "fixture")
    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}",
            False,
            None,
            24000,
            key="fixture",
            settings=config,
        )
        await session.start()
        try:
            turn = session.turn("Hello")
            if outcome == "completed":
                task = asyncio.create_task(anext(turn))
                await asyncio.sleep(0.85)
                recognize.assert_not_awaited()
                assert (await asyncio.wait_for(task, 4)).text == "Friday"
            else:
                with pytest.raises(ConnectionError) as err:
                    await asyncio.wait_for(anext(turn), 4)
                assert "private" not in str(err.value)
                recognize.assert_not_awaited()
        finally:
            await session.close()


@pytest.mark.parametrize("race", ["early", "late", None])
async def test_realtime_voice_worker_interruption(profile, monkeypatch, race):
    observed = []

    async def bot(ws):
        await configure(ws)
        await input_turn(ws, "first")
        await delta(ws, "first", b"bb")
        observed.append(json.loads(await ws.recv()))
        observed.append(json.loads(await ws.recv()))
        await delta(ws, "first", b"xx")
        await finish(ws, "first", "completed" if race else "cancelled")
        error = {"code": "response_cancel_not_active", "event_id": observed[0]["event_id"]}
        if race == "early":
            await emit(ws, "error", error=error)
        await emit(
            ws,
            "conversation.item.truncated",
            item_id="msg-first",
            content_index=0,
            audio_end_ms=observed[1]["audio_end_ms"],
        )
        await input_turn(ws, "second")
        if race == "late":
            await emit(ws, "error", error=error)
        await delta(ws, "second", b"cc")
        await finish(ws, "second")
        await ws.wait_closed()

    async def recognize(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        count = int(headers.lower().split(b"content-length: ")[1].split(b"\r")[0])
        data = await reader.readexactly(count)
        phrase = (
            "Friday"
            if b"cc" * 100 in data and b"bb" * 100 not in data and b"xx" * 100 not in data
            else "Unexpected"
        )
        writer.write(
            b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + json.dumps({"text": phrase}).encode()
        )
        await writer.drain()
        writer.close()

    async with (
        serve(bot, "127.0.0.1", 0) as ws,
        await asyncio.start_server(recognize, "127.0.0.1", 0) as http,
    ):
        monkeypatch.setattr(
            realtime, "ENDPOINT", f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}"
        )
        monkeypatch.setenv("STUDIO_STT_URL", f"http://127.0.0.1:{http.sockets[0].getsockname()[1]}")
        registry, speech = adapters()
        session = registry["openai-realtime"].factory()
        session.speech_env = speech["openai-realtime"]["stt"]["default"].environment("STT")
        clip = {"pcm": base64.b64encode(b"ab" * 1600).decode()}
        try:
            async with asyncio.timeout(20):
                await session.start()
                replies = [
                    e async for e in session.turn({"text": clip, "interrupt": clip, "after_ms": 30})
                ]
                assert [e.kind for e in replies] == ["interruption", "agent"]
                assert replies[1].text == "Friday"
                assert (
                    observed[0]["type"] == "response.cancel"
                    and observed[0]["response_id"] == "first"
                )
                assert observed[0]["event_id"]
                assert (
                    observed[1]["type"] == "conversation.item.truncate"
                    and observed[1]["item_id"] == "msg-first"
                )
                assert 0 <= observed[1]["audio_end_ms"] <= 100
        finally:
            await session.close()


@pytest.mark.parametrize("ack", ["missing", "wrong", "unrelated"])
async def test_missing_or_mismatched_interruption_receipt(profile, monkeypatch, ack):
    async def bot(ws):
        await configure(ws)
        await input_turn(ws, "first")
        await delta(ws, "first", b"bb")
        await ws.recv()
        await ws.recv()
        await finish(ws, "first", "cancelled")
        if ack == "wrong":
            await emit(
                ws, "conversation.item.truncated", item_id="other", content_index=0, audio_end_ms=5
            )
        elif ack == "unrelated":
            await emit(
                ws, "error", error={"code": "response_cancel_not_active", "event_id": "other"}
            )
        else:
            await asyncio.sleep(0.18)
            await ws.close()
        await ws.wait_closed()

    recognize = AsyncMock(return_value="Stale")
    monkeypatch.setattr(pcm, "transcribe", recognize)
    monkeypatch.setattr(pcm, "caller_audio", AsyncMock(return_value=b"ab" * 2400))
    _, config = realtime.settings(profile, "fixture")
    async with serve(bot, "127.0.0.1", 0) as ws:
        session = pcm.PcmSocket(
            f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}",
            False,
            None,
            24000,
            key="fixture",
            settings=config,
        )
        await session.start()
        try:
            async with asyncio.timeout(5):
                with pytest.raises(ConnectionError, match="Realtime|Voice call ended"):
                    async for _ in session.turn(
                        {"text": "Ask", "interrupt": "Instead", "after_ms": 10}
                    ):
                        pass
                recognize.assert_not_awaited()
        finally:
            await session.close()


@pytest.mark.parametrize("outcome", ["settings", "error", "tools", "vad", "rate"])
async def test_realtime_setup_checks_ack_before_sending_audio(profile, outcome):
    _, config = realtime.settings(profile, "fixture")
    ack = json.loads(json.dumps(config["session"]))
    if outcome == "tools":
        ack["tools"] = [{"type": "function"}]
    if outcome == "rate":
        ack["audio"]["input"]["format"]["rate"] = 16000
    if outcome == "vad":
        ack["audio"]["input"]["turn_detection"] = {"type": "server_vad"}
    session = pcm.PcmSocket("ws://localhost", False, None, 24000, settings=config)
    session.socket = AsyncMock()
    session.socket.recv.side_effect = [
        json.dumps({"type": "session.created"}),
        json.dumps({"type": "rate_limits.updated"}),
        json.dumps({"type": "error" if outcome == "error" else "session.updated", "session": ack}),
    ]
    if outcome == "settings":
        await session.realtime.configure()
    else:
        with pytest.raises(ConnectionError):
            await session.realtime.configure()
    assert session.socket.send.await_count == 1
