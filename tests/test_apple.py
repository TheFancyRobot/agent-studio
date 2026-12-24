import asyncio
import os
import subprocess
import sys
import wave
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from agent_studio import apple
from agent_studio.adapters import Pipecat, speech_profiles
from agent_studio.providers import synthesize, transcribe
from agent_studio.voice_worker import VoiceProcess
from agent_studio.workspace import Workspace, init

BRIDGE_PORT = os.getenv("STUDIO_TEST_WYOMING_APPLE_PORT")
SIRI_VOICE = os.getenv("STUDIO_TEST_WYOMING_SIRI_VOICE")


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
    await check_spoken_reply(tmp_path, monkeypatch, "apple")


@pytest.mark.skipif(
    sys.platform != "darwin" or not BRIDGE_PORT,
    reason="Opt in with a local Wyoming Apple Speech recognition port",
)
async def test_wyoming_reply_through_pipecat(tmp_path, monkeypatch):
    url = f"wyoming://127.0.0.1:{int(BRIDGE_PORT)}"
    monkeypatch.setenv("STUDIO_STT_URL", url)
    await check_spoken_reply(tmp_path, monkeypatch, url)


@pytest.mark.skipif(
    sys.platform != "darwin" or not BRIDGE_PORT or not SIRI_VOICE,
    reason="Opt in with a local Wyoming Apple Speech port and an English Siri voice ID",
)
async def test_siri_caller_through_pipecat(tmp_path, monkeypatch):
    pytest.importorskip("wyoming")
    from wyoming.event import async_write_event
    from wyoming.info import Describe, Info

    from agent_studio.wyoming import exchange

    url = f"wyoming://127.0.0.1:{int(BRIDGE_PORT)}"
    # The bridge can silently substitute its default voice for an unknown name.
    async with exchange(url) as (response, writer):
        await async_write_event(Describe().event(), writer)
        info = Info.from_event(await response.event())
        assert SIRI_VOICE in {
            voice.name
            for program in info.tts
            if program.name == "apple-speech" and program.installed
            for voice in program.voices
            if voice.installed
        }
    monkeypatch.setenv("STUDIO_STT_URL", url)
    await check_spoken_reply(tmp_path, monkeypatch, url, SIRI_VOICE)


async def check_spoken_reply(tmp_path, monkeypatch, provider, voice=None):
    import base64
    import json

    from websockets.asyncio.server import serve

    pytest.importorskip("pipecat")
    reply = await synthesize("Your appointment is confirmed for Friday at ten in the morning.")
    with wave.open(reply) as wav:
        pcm = wav.readframes(wav.getnframes())
    caller = bytearray()
    formats = set()
    if voice:
        monkeypatch.setenv("STUDIO_TTS_URL", provider)
        monkeypatch.setenv("STUDIO_TTS_VOICE", voice)

    async def bot(ws):
        async def emit(kind, **data):
            await ws.send(json.dumps({"label": "rtvi-ai", "type": kind, "data": data, "id": "1"}))

        replied = False
        async for message in ws:
            item = json.loads(message)
            if item["type"] == "client-ready":
                await emit("bot-ready", version="1.0.0", config=[])
            elif item["type"] == "raw-audio":
                data = item["data"]
                chunk = base64.b64decode(data["base64Audio"])
                if voice:
                    formats.add((data["sampleRate"], data["numChannels"]))
                    caller.extend(chunk)
                if replied or not any(chunk):
                    continue
                replied = True
                await emit("bot-llm-started")
                await emit("bot-llm-text", text="Thursday at 10")
                await emit("bot-llm-stopped")
                await emit("bot-started-speaking")
                await emit("eval-bot-audio", audio=base64.b64encode(pcm).decode(), sampleRate=16000)
                await emit("bot-stopped-speaking")

    async with serve(bot, "127.0.0.1", 0) as server:
        monkeypatch.setenv(
            "STUDIO_PIPECAT_URL", f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        )
        init(tmp_path, examples=True)
        studio = Workspace(tmp_path)
        try:
            (id,) = studio.launch("confirm", "", "pipecat-speech", False, None)
            await asyncio.wait_for(studio.jobs[id], 85)
            run = studio.get(id)
            assert run["execution"] == "completed", run.get("error")
            assert run["speech"]["stt"]["provider"] == provider
            events = run["attempts"][0]["events"]
            assert events[-2]["kind"] == "generated" and "Thursday" in events[-2]["text"]
            assert events[-1]["kind"] == "agent" and "friday" in events[-1]["text"].lower()
            assert run["verdict"] == "fail"
        finally:
            await studio.stop()
    if voice:
        assert run["speech"]["tts"]["provider"] == provider
        assert run["speech"]["tts"]["voice"] == voice
        assert formats == {(16000, 1)}
        heard = await transcribe(segment(caller))
        assert "next appointment" in heard.lower(), heard


def test_apple_requires_macos(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(ValueError, match="macOS"):
        apple.build()


@pytest.fixture
def helper_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(apple, "__file__", str(tmp_path / "apple.py"))
    (tmp_path / "AppleSpeech.swift").write_text("source")
    (tmp_path / "AppleSpeech.plist").write_text("metadata")
    return tmp_path / "Library/Caches/com.thefancyrobot.agent-studio.speech"


def test_helper_cache_reuse_and_recovery(helper_cache, monkeypatch):
    builds = []

    def run(args, **kwargs):
        if args[0] == "/usr/bin/swiftc":
            builds.append(args[1])
            args[-1].write_bytes(b"compiled")
            args[-1].chmod(0o700)
        elif "--verify" in args:
            binary = args[-1] / "Contents/MacOS/AppleSpeech"
            return subprocess.CompletedProcess(args, int(binary.read_bytes() != b"compiled"))

    monkeypatch.setattr(apple.subprocess, "run", run)
    app = Path(apple.build())
    assert app.is_relative_to(helper_cache)
    assert helper_cache.stat().st_mode & 0o077 == 0
    assert Path(apple.build()) == app and len(builds) == 1
    binary = app / "Contents/MacOS/AppleSpeech"
    binary.write_bytes(b"corrupt")
    assert Path(apple.build()) == app and len(builds) == 2
    assert binary.read_bytes() == b"compiled"
    binary.unlink()
    binary.symlink_to(sys.executable)
    assert Path(apple.build()) == app and not binary.is_symlink()
    for name in ("AppleSpeech.swift", "AppleSpeech.plist"):
        (Path(apple.__file__).parent / name).write_text("updated")
        new = Path(apple.build())
        assert new != app and app.is_dir()
        app = new
    assert len(builds) == 5


def test_helper_failed_build_is_not_published(helper_cache, monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "swiftc")

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(ValueError, match="Cannot build"):
        apple.build()
    assert not list(helper_cache.iterdir())


@pytest.mark.parametrize("linked", [False, True])
def test_helper_refuses_unsafe_cache(helper_cache, tmp_path, linked):
    helper_cache.parent.mkdir(parents=True)
    if linked:
        helper_cache.symlink_to(tmp_path)
    else:
        helper_cache.mkdir()
        helper_cache.chmod(0o755)
    with pytest.raises(ValueError, match="cache"):
        apple.build()


@pytest.mark.parametrize(
    "status, reason", [(2, "locale"), (3, "Privacy"), (6, "Dictation"), (5, "failed")]
)
async def test_preflight_stops_before_call(tmp_path, monkeypatch, status, reason):
    pytest.importorskip("pipecat")
    init(tmp_path, examples=True)
    monkeypatch.setattr(apple, "build", lambda: "/private/helper")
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


@pytest.mark.skipif(
    sys.platform != "darwin" or os.getenv("STUDIO_TEST_APPLE_SPEECH") != "1",
    reason="Opt in on a Mac with en-US Dictation enabled",
)
async def test_interrupt_after_slow_tool(tmp_path, monkeypatch):
    import base64
    import json

    from websockets.asyncio.server import serve

    pytest.importorskip("pipecat")
    monkeypatch.setenv("STUDIO_PIPECAT_RESULTS", "1")

    async def audio(line):
        with wave.open(await synthesize(line)) as f:
            return base64.b64encode(f.readframes(f.getnframes())).decode()

    intro = "Let me check the calendar for an available appointment."
    confirmation = "I can confirm your appointment on Friday morning."
    correction = "Your new appointment is on Monday afternoon."
    intro_pcm, confirmation_pcm, correction_pcm, clip = [
        await audio(line)
        for line in [intro, confirmation, correction, "Actually please make it Monday instead."]
    ]
    speaking = asyncio.Event()
    sockets = []

    async def bot(ws):
        sockets.append(ws)

        async def emit(kind, **data):
            await ws.send(json.dumps({"label": "rtvi-ai", "type": kind, "id": "1", "data": data}))

        async def talk(line, samples):
            await emit("bot-llm-started")
            await emit("bot-llm-text", text=line)
            await emit("bot-llm-stopped")
            await emit("bot-started-speaking")
            await emit("eval-bot-audio", audio=samples, sampleRate=16000)

        state = 0
        async for message in ws:
            item = json.loads(message)
            if item["type"] == "client-ready":
                await emit("bot-ready", version="1.0.0", config=[])
            elif item["type"] == "raw-audio" and any(base64.b64decode(item["data"]["base64Audio"])):
                if state == 0:
                    state = 1
                    await talk(intro, intro_pcm)
                    await emit("bot-stopped-speaking")
                    await emit(
                        "llm-function-call-in-progress",
                        function_name="reschedule",
                        arguments={"day": "Friday"},
                        tool_call_id="probe",
                    )
                    await asyncio.sleep(4.8)
                    await emit(
                        "llm-function-call-stopped",
                        function_name="reschedule",
                        tool_call_id="probe",
                        result={"day": "Friday"},
                        cancelled=False,
                    )
                    await talk(
                        confirmation + " Please also bring a passport and a payment card.",
                        confirmation_pcm,
                    )
                    await emit(
                        "llm-function-call-in-progress",
                        function_name="notify",
                        arguments={},
                        tool_call_id="late",
                    )
                    speaking.set()
                elif state == 1 and interrupting.is_set():
                    state = 2
                    await emit("bot-interrupted")
                    await emit(
                        "llm-function-call-stopped",
                        function_name="notify",
                        tool_call_id="late",
                        result={"sent": True},
                        cancelled=False,
                    )
                    await asyncio.sleep(0.9)
                    await talk(correction, correction_pcm)
                    await emit("bot-stopped-speaking")

    interrupting = asyncio.Event()
    async with serve(bot, "127.0.0.1", 0) as ws:
        monkeypatch.setenv("STUDIO_PIPECAT_URL", f"ws://127.0.0.1:{ws.sockets[0].getsockname()[1]}")
        init(tmp_path, examples=True)
        w = Workspace(tmp_path)
        try:
            (rid,) = w.launch(
                "reschedule", "m2-spoken", "pipecat-speech", True, "spoken-retry", record=True
            )

            def events():
                return w.snapshot(rid)["attempts"][0]["events"]

            async def wait_for(test):
                async with asyncio.timeout(25):
                    while not test():
                        r = w.snapshot(rid)
                        if not r["busy"]:
                            raise AssertionError((r.get("error"), r.get("execution")))
                        await asyncio.sleep(0.08)

            await wait_for(lambda: w.snapshot(rid).get("audio_turn") == 1)
            w.send(rid, "Can you move the appointment to Friday morning?")
            await asyncio.wait_for(speaking.wait(), 25)
            await wait_for(
                lambda: any(
                    e["kind"] == "agent" and "friday" in e["text"].lower() for e in events()
                )
            )
            live = w.snapshot(rid)["live"]
            interrupting.set()
            await w.send_audio(rid, live["turn"], clip, live["window"])
            await wait_for(lambda: w.snapshot(rid).get("audio_turn") == 3)
            w.send(rid, None)
            await asyncio.wait_for(w.jobs[rid], 15)
            r = w.get(rid)
            assert (
                len(sockets) == 1
                and r["execution"] == "completed"
                and r["attempts"][0]["recording"] == "available"
            )
            results = [e for e in events() if e["kind"] == "result"]
            assert [(e["turn"], e["data"]) for e in results] == [
                (1, {"day": "Friday"}),
                (1, {"sent": True}),
            ]
            assert results[1]["id"] > next(e["id"] for e in events() if e["kind"] == "interruption")
            assert any(e["kind"] == "generated" and "passport" in e["text"] for e in events())
            assert all("passport" not in e["text"] for e in events() if e["kind"] == "agent")
            assert [e["data"]["status"] for e in events() if e["kind"] == "interruption"] == [
                "sent",
                "reported",
            ]
            assert any(
                e["kind"] == "agent" and e["turn"] == 2 and "monday" in e["text"].lower()
                for e in events()
            )
            assert any(e["kind"] == "agent" and "check" in e["text"].lower() for e in events())
        finally:
            await w.stop()
