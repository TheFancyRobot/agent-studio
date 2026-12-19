import asyncio
import os
import sys
import wave
from io import BytesIO
from unittest.mock import AsyncMock

import pytest

from agent_studio import apple
from agent_studio.adapters import Pipecat, speech_profiles
from agent_studio.providers import synthesize, transcribe
from agent_studio.voice_worker import VoiceProcess
from agent_studio.workspace import Workspace, init


@pytest.fixture(autouse=True)
def apple_settings(monkeypatch):
    for name in os.environ.copy():
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("STUDIO_PIPECAT_URL", "ws://localhost:8766")
    monkeypatch.setenv("STUDIO_TTS_URL", "apple")
    monkeypatch.setenv("STUDIO_STT_URL", "apple")


def test_locales_and_no_keys(monkeypatch):
    monkeypatch.setenv("STUDIO_STT_PROFILES", "french")
    monkeypatch.setenv("STUDIO_STT_FRENCH_URL", "apple")
    monkeypatch.setenv("STUDIO_STT_FRENCH_MODEL", "fr-CA")
    profiles = speech_profiles("STT")
    assert profiles["default"].identity()["model"] == "en-US"
    assert profiles["french"].environment("stt") == {
        "STUDIO_STT_URL": "apple",
        "STUDIO_STT_MODEL": "fr-CA",
    }
    monkeypatch.setenv("STUDIO_STT_FRENCH_KEY", "secret")
    with pytest.raises(ValueError, match="KEY"):
        speech_profiles("STT")
    monkeypatch.delenv("STUDIO_STT_FRENCH_KEY")
    monkeypatch.setenv("STUDIO_STT_FRENCH_MODEL", "../model")
    with pytest.raises(ValueError, match="locale"):
        speech_profiles("STT")


@pytest.mark.skipif(
    sys.platform != "darwin" or os.getenv("STUDIO_TEST_APPLE_SPEECH") != "1",
    reason="Opt in on a Mac with en-US Dictation enabled",
)
async def test_native_reply_through_pipecat(tmp_path, monkeypatch):
    import base64
    import json

    from websockets.asyncio.server import serve

    pytest.importorskip("pipecat")
    reply = await synthesize("Your appointment is confirmed for Friday at ten in the morning.")
    with wave.open(reply) as wav:
        pcm = wav.readframes(wav.getnframes())

    async def bot(ws):
        async def emit(kind, **data):
            await ws.send(json.dumps({"label": "rtvi-ai", "type": kind, "data": data, "id": "1"}))

        async for message in ws:
            item = json.loads(message)
            if item["type"] == "client-ready":
                await emit("bot-ready", version="1.0.0", config=[])
            elif item["type"] == "raw-audio" and any(base64.b64decode(item["data"]["base64Audio"])):
                await emit("bot-llm-started")
                await emit("bot-llm-text", text="Thursday at 10")
                await emit("bot-llm-stopped")
                await emit("bot-started-speaking")
                await emit("eval-bot-audio", audio=base64.b64encode(pcm).decode(), sampleRate=16000)
                await emit("bot-stopped-speaking")
                async for _ in ws:
                    pass  # Drain the paced caller audio until the worker disconnects.
                return

    async with serve(bot, "127.0.0.1", 0) as server:
        monkeypatch.setenv(
            "STUDIO_PIPECAT_URL", f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        )
        init(tmp_path)
        studio = Workspace(tmp_path)
        try:
            (id,) = studio.launch("confirm", "", "pipecat-speech", False, None)
            await asyncio.wait_for(studio.jobs[id], 85)
            run = studio.get(id)
            assert run["execution"] == "completed", run.get("error")
            events = run["attempts"][0]["events"]
            assert events[-2]["kind"] == "generated" and "Thursday" in events[-2]["text"]
            assert events[-1]["kind"] == "agent" and "friday" in events[-1]["text"].lower()
            assert run["verdict"] == "fail"
        finally:
            await studio.stop()


def test_apple_requires_macos(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(ValueError, match="macOS"):
        apple.build(tmp_path)


@pytest.mark.parametrize(
    "status, reason", [(2, "locale"), (3, "Privacy"), (6, "Dictation"), (5, "failed")]
)
async def test_preflight_stops_before_call(tmp_path, monkeypatch, status, reason):
    pytest.importorskip("pipecat")
    init(tmp_path)
    monkeypatch.setattr(apple, "build", lambda folder: "/private/helper")
    probe = AsyncMock(return_value=bytes([status]))
    start = AsyncMock()
    monkeypatch.setattr(apple, "_exchange", probe)
    monkeypatch.setattr(VoiceProcess, "start", start)
    studio = Workspace(tmp_path)
    try:
        (id,) = studio.launch("confirm", "", "pipecat-speech", False, None, record=True)
        await studio.jobs[id]
        probe.assert_awaited_once_with("/private/helper", "en-US", 0, b"")
        start.assert_not_called()
        run = studio.get(id)
        assert run["execution"] == "error" and reason in run["error"]
        assert not run["attempts"][0]["events"]
        assert run["speech"]["stt"] == {
            "provider": "apple",
            "model": "en-US",
            "name": "default",
            "voice": "",
        }
        assert "/private/helper" not in str(run)
    finally:
        await studio.stop()


def segment(pcm, channels=1):
    audio = BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setparams((channels, 2, 16000, 0, "NONE", "none"))
        wav.writeframes(pcm)
    return audio.getvalue()


async def test_only_valid_pcm_and_final_text(monkeypatch):
    monkeypatch.setenv("STUDIO_APPLE_HELPER", "/private/helper")
    monkeypatch.setenv("STUDIO_STT_MODEL", "fr-CA")
    exchange = AsyncMock(return_value=b"\x00Vendredi")
    monkeypatch.setattr(apple, "_exchange", exchange)
    pcm = b"ab" * 800
    for invalid in (segment(pcm, 2), segment(b""), segment(pcm)[:-2], segment(pcm * 1201)):
        with pytest.raises(apple.AppleSpeechError):
            await transcribe(invalid)
    exchange.assert_not_called()
    assert await transcribe(segment(pcm)) == "Vendredi"
    exchange.assert_awaited_once_with("/private/helper", "fr-CA", 16000, pcm)
    for reply in (b"", b"\x00", b"\x05partial"):
        exchange.return_value = reply
        with pytest.raises(apple.AppleSpeechError):
            await transcribe(segment(pcm))


@pytest.mark.parametrize(
    "connect, audio, reason",
    [
        (False, None, "Cannot start"),
        (True, None, "permission prompt"),
        (True, segment(b"ab"), "recognition timed out"),
    ],
)
async def test_helper_timeouts(monkeypatch, connect, audio, reason):
    deadlines = []
    timeout = asyncio.timeout
    peer = None

    def short_timeout(seconds):
        deadlines.append(seconds)
        return timeout(0.2)

    async def launch(*args, **kwargs):
        nonlocal peer
        if connect:
            _, peer = await asyncio.open_unix_connection(args[5])
        proc = AsyncMock()
        proc.wait.return_value = proc.returncode = 0
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(asyncio, "timeout", short_timeout)
    try:
        with pytest.raises(apple.AppleSpeechError, match=reason):
            await apple.recognize("/helper", "en-US", audio)
        assert deadlines == ([10, 45] if connect else [10])
    finally:
        if peer:
            peer.close()


@pytest.mark.parametrize("cancel", [False, True])
async def test_helper_protocol_and_cleanup(monkeypatch, cancel):
    connected = asyncio.Event()
    pcm = b"ab" * 800

    async def launch(*args, env, **kwargs):
        nonlocal path, reader, writer
        assert not any(key.startswith("STUDIO_") for key in env)
        assert args[:5] == ("/usr/bin/open", "-n", "-g", "/helper", "--args")
        path = args[5]
        assert args[6:] == ("en-US", "16000", str(len(pcm)))
        reader, writer = await asyncio.open_unix_connection(path)
        connected.set()
        proc = AsyncMock()
        proc.wait.return_value = proc.returncode = 0
        return proc

    path = reader = writer = None
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    async with asyncio.timeout(3):
        job = asyncio.create_task(apple.recognize("/helper", "en-US", segment(pcm)))
        await connected.wait()
        try:
            assert await reader.readexactly(len(pcm)) == pcm
            if cancel:
                job.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await job
                assert await reader.read() == b""
            else:
                writer.write(b"\x00Friday")
                writer.close()
                assert await job == "Friday"
            assert not os.path.exists(path)
        finally:
            writer.close()


async def test_failed_transcription_cannot_score_a_generated_reply(monkeypatch):
    monkeypatch.setattr("agent_studio.adapters.speak", AsyncMock())
    agent = Pipecat("ws://localhost", True, True)
    agent.stream = AsyncMock()
    agent.stream.next_any.side_effect = [
        {"type": "llm_response", "text": "Friday"},
        {"type": "harness_error", "text": "Private diagnostic"},
    ]
    response = agent.turn("Hello")
    assert (await anext(response)).kind == "generated"
    with pytest.raises(ConnectionError, match="^Pipecat reported a session error$"):
        await anext(response)
