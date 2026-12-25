import asyncio
import base64
import json
import wave
from io import BytesIO

import pytest
from websockets.asyncio.server import serve

from agent_studio.adapters import Pipecat, adapters
from agent_studio.voice_worker import VoiceProcess


def test_invalid_result_setting(monkeypatch):
    monkeypatch.setenv("STUDIO_PIPECAT_URL", "ws://127.0.0.1:19834/slow")
    monkeypatch.setenv("STUDIO_PIPECAT_RESULTS", "all")
    with pytest.raises(ValueError, match="STUDIO_PIPECAT_RESULTS"):
        adapters()


@pytest.mark.parametrize(
    ("source", "results", "cancelled"),
    [
        ("tts", False, False),
        ("tts", True, False),
        ("text", True, False),
        ("large", True, False),
        ("microphone", True, True),
        ("text", False, False),
    ],
)
async def test_pipecat(source, results, cancelled, monkeypatch):
    audio = source not in ("text", "large")
    pcm = bytes([5, 9]) * 3200

    async def speech(text):
        audio = BytesIO()
        with wave.open(audio, "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", "none"))
            f.writeframes(bytes([8, 9]) * 3200)
        audio.seek(0)
        return audio

    monkeypatch.setattr("agent_studio.providers.synthesize", speech)
    pytest.importorskip("pipecat")

    levels = []

    async def target(ws):
        async def send_event(kind, **data):
            await ws.send(json.dumps({"label": "rtvi-ai", "type": kind, "data": data, "id": "1"}))

        replied = False
        async for msg in ws:
            item = json.loads(msg)
            if item["type"] == "client-message" and item["data"]["t"] == "eval-configure":
                levels.append(item["data"]["d"]["function_call_report_level"])
            if item["type"] == "client-ready":
                await send_event("bot-ready", version="1.0.0", config=[])
            if item["type"] == "send-text" or (
                item["type"] == "raw-audio"
                and any(base64.b64decode(item["data"]["base64Audio"]))
                and not replied
            ):
                assert (item["type"] == "raw-audio") == audio
                if source == "microphone":
                    assert pcm[:80] in base64.b64decode(item["data"]["base64Audio"])
                    for stamp, user, phrase in [
                        ("1", "a", "Friday"),
                        ("1", "a", "Friday"),
                        ("1", "b", "Friday"),
                        ("2", "b", "Friday"),
                        ("2", "b", "Monday"),
                        ("", "a", "Monday"),
                        ("", "a", "Monday"),
                    ]:
                        await send_event(
                            "user-input",
                            input_type="transcription",
                            timestamp=stamp,
                            user_id=user,
                            text=phrase,
                            final=True,
                        )
                replied = True
                for final in (None, "false", 1):
                    await send_event(
                        "user-input", input_type="transcription", text="Invalid", final=final
                    )
                if source == "tts":
                    await send_event(
                        "user-input", input_type="transcription", text="Draft", final=False
                    )
                    await send_event("user-input", input_type="transcription", text=" ", final=True)
                await send_event("bot-llm-started")
                await send_event("bot-llm-text", text="Let me check.")
                await send_event("bot-llm-stopped")
                await send_event(
                    "llm-function-call-in-progress",
                    function_name="book",
                    arguments={"day": "Friday"},
                    tool_call_id="test",
                )
                if results and not cancelled:
                    await send_event(
                        "llm-function-call-in-progress",
                        function_name="book",
                        tool_call_id="test",
                        arguments={"day": "Friday"},
                    )
                    # Neither a late result from another turn nor an unrelated tool
                    # with this call ID can satisfy the current result check.
                    for name, call_id in [("book", "old"), ("different", "test")]:
                        await send_event(
                            "llm-function-call-stopped",
                            function_name=name,
                            tool_call_id=call_id,
                            cancelled=False,
                            result={"saved": "stale"},
                        )
                await asyncio.sleep(1)
                await send_event(
                    "llm-function-call-stopped",
                    function_name="book",
                    tool_call_id="test",
                    cancelled=cancelled,
                    result={"secret": "x" * 130000}
                    if source == "large"
                    else False
                    if source == "tts"
                    else {"saved": True},
                )
                await send_event(
                    "llm-function-call-stopped",
                    function_name="book",
                    tool_call_id="test",
                    cancelled=False,
                    result={"saved": "duplicate"},
                )
                await send_event("bot-llm-started")
                await send_event(
                    "bot-llm-text", text="Friday" if audio else item["data"]["content"]
                )
                await send_event("bot-llm-stopped")

    async with serve(target, "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        if not audio:
            monkeypatch.setenv("STUDIO_PIPECAT_URL", url)
            if results:
                monkeypatch.setenv("STUDIO_PIPECAT_RESULTS", "1")
            else:
                monkeypatch.delenv("STUDIO_PIPECAT_RESULTS", raising=False)
            agent = adapters()[0]["pipecat"].factory()
        else:
            agent = (Pipecat if source == "tts" else VoiceProcess)(url, True, results=results)
        try:
            async with asyncio.timeout(15):
                await agent.start()
                turn = (
                    {"pcm": base64.b64encode(pcm).decode()} if source == "microphone" else "Friday"
                )
                events = [event async for event in agent.turn(turn)]
                if source == "microphone":
                    finals = [e.text for e in events if e.kind == "recognition"]
                    assert finals == ["Friday"] * 3 + ["Monday"] * 3
                    events = [e for e in events if e.kind != "recognition"]
                if source == "tts":
                    count = 4 if results else 3
                    assert events[:-count] in (
                        [{"partial": ""}],
                        [{"partial": "Draft"}, {"partial": ""}],
                    )
                    events = events[-count:]
                    assert "Draft" not in str(agent.stream.events_seen)
                assert levels == [{"*": "full" if results else "arguments"}]
                saved = [(e.name, e.data) for e in events if e.kind == "result"]
                expected = {"value": False} if source == "tts" else {"saved": True}
                if source == "large":
                    expected = {}
                    assert "size limit" in events[-2].text
                assert saved == ([("book", expected)] if results and not cancelled else [])
                assert events[-1].text == "Friday"
                assert events[0].text == "Let me check."
                assert events[1].data["day"] == "Friday"
                assert sum(e.kind == "tool" for e in events) == 1
        finally:
            await agent.close()


@pytest.mark.parametrize("backend", ["http://127.0.0.1:8085/v1", "deepgram"])
async def test_speech_contract(backend, monkeypatch):
    import httpx

    from agent_studio.providers import transcribe

    monkeypatch.setenv("STUDIO_STT_URL", backend)
    monkeypatch.setenv("STUDIO_STT_MODEL", "test-recognition")
    monkeypatch.setenv("STUDIO_STT_KEY", "fixture")

    def service(request):
        assert b"RIFF" in request.content
        if backend == "deepgram":
            assert request.url.host == "api.deepgram.com"
            assert request.headers["authorization"] == "Token fixture"
            assert request.url.params["model"] == "test-recognition"
            return httpx.Response(
                200, json={"results": {"channels": [{"alternatives": [{"transcript": "Friday"}]}]}}
            )
        assert request.url.path == "/v1/audio/transcriptions"
        assert request.headers["authorization"] == "Bearer fixture"
        assert b"test-recognition" in request.content
        return httpx.Response(200, json={"text": "Friday"})

    assert await transcribe(b"RIFF", httpx.MockTransport(service)) == "Friday"


async def test_spoken_turn_distinguishes_generated_text(monkeypatch):
    from unittest.mock import AsyncMock

    from agent_studio.evaluation import check
    from agent_studio.schema import Check

    monkeypatch.setattr("agent_studio.adapters.speak", AsyncMock())
    adapter = Pipecat("ws://localhost", True, True)
    adapter.stream = AsyncMock()
    adapter.stream.next_any.side_effect = [
        {"type": "user_transcription", "transcript": "Can you confirm?"},
        {"type": "llm_response", "text": "Thursday"},
        {"type": "response", "text": "previous", "stale": True},
        {"type": "response", "text": "Friday"},
        TimeoutError(),
    ]
    events = [event.model_dump() async for event in adapter.turn("Can you confirm?")]
    assert [e["kind"] for e in events] == ["recognition", "generated", "agent"]
    attempt = {
        "execution": "completed",
        "events": [dict(e, id=i, turn=1) for i, e in enumerate(events, 1)],
    }
    rule = Check(kind="contains", name="Day", expect="Friday")
    result = await check(rule, attempt, False, None)
    assert result["outcome"] == "pass" and result["evidence"] == [3]
    rule.expect = "Thursday"
    assert (await check(rule, attempt, False, None))["outcome"] == "fail"


@pytest.mark.parametrize("audio", [False, True])
async def test_pending_harness_error_stops_caller_send(monkeypatch, audio):
    from unittest.mock import AsyncMock

    pytest.importorskip("pipecat")
    from pipecat.evals.events import EvalEventStream
    from pipecat.evals.results import EvalTrace

    bot = Pipecat("ws://localhost", audio)
    bot.stream = EvalEventStream(bot_audio=False, trace=EvalTrace())
    bot.client = AsyncMock()

    async def fail(text):
        bot.stream.harness_failed("Private diagnostic")
        await bot.stream.append({"type": "harness_error", "text": "Private diagnostic"})

    if audio:
        monkeypatch.setattr("agent_studio.providers.synthesize", fail)
    else:
        await fail("Hello")
    async with asyncio.timeout(1):
        with pytest.raises(ConnectionError, match="^Pipecat reported a session error$"):
            await anext(bot.turn("Hello"))
    bot.client.send_text.assert_not_called()
    bot.client.play.assert_not_called()


async def test_greeting_during_synthesis_is_discarded(monkeypatch):
    from unittest.mock import AsyncMock

    pytest.importorskip("pipecat")
    from pipecat.evals.events import EvalEventStream
    from pipecat.evals.results import EvalTrace

    bot = Pipecat("ws://localhost", True)
    bot.stream = EvalEventStream(bot_audio=False, trace=EvalTrace())
    bot.client = AsyncMock()

    async def speech(text):
        await bot.stream.append({"type": "llm_response", "text": "Old greeting"})

    async def play(path):
        assert bot.stream.input_sent_at > 0
        await bot.stream.append({"type": "llm_response", "text": "Current answer"})

    bot.client.play.side_effect = play
    monkeypatch.setattr("agent_studio.providers.synthesize", speech)
    assert [e.text async for e in bot.turn("Hello")] == ["Current answer"]


@pytest.mark.parametrize(
    "mode", ["reported", "unconfirmed", "missed", "restart", "late", "slow_tts"]
)
async def test_interruption_evidence(mode, monkeypatch):
    from unittest.mock import AsyncMock

    from agent_studio.evaluation import check
    from agent_studio.schema import Check

    pytest.importorskip("pipecat")
    from pipecat.evals.events import EvalEventStream
    from pipecat.evals.results import EvalTrace

    bot = Pipecat("ws://localhost", True)
    bot.stream = EvalEventStream(bot_audio=False, trace=EvalTrace())
    bot.client = AsyncMock()
    played = []
    missed = mode in ("missed", "restart")
    slow = mode == "slow_tts"

    async def delayed_speech():
        await asyncio.sleep(1.1)
        await emit("bot-started-speaking")

    if mode == "restart":
        append = bot.stream.append

        async def restart_before_dispatch(event):
            if event["type"] == "studio_dispatch":
                await append({"type": "llm_started"})
            await append(event)

        monkeypatch.setattr(bot.stream, "append", restart_before_dispatch)

    async def emit(kind, **data):
        item = bot.stream.rtvi_message_to_event({"type": kind, "data": data})
        if item:
            await bot.stream.append(item)

    async def play(line):
        played.append(line)
        if line == "first":
            await emit("bot-interrupted")
            await emit("bot-llm-started")
            if slow:
                await emit("bot-llm-text", text="First reply")
                await emit("bot-llm-stopped")
                await emit("bot-llm-started")
                await emit("bot-llm-stopped")
                return
            if not missed:
                await bot.stream.append(
                    {"type": "function_call", "call_id": "a", "name": "book", "args": {}}
                )
            await emit("bot-started-speaking")
            await emit("bot-llm-text", text="First reply")
            await emit("bot-llm-stopped")
            if missed:
                await emit("bot-stopped-speaking")
        else:
            if not missed and not slow:
                await bot.stream.append(
                    {
                        "type": "function_call_stopped",
                        "name": "book",
                        "args": {"tool_call_id": "a"},
                        "result": {"saved": True},
                    }
                )
            if mode == "reported":
                await emit("bot-interrupted")
            await emit("bot-llm-started")
            await emit("bot-llm-text", text="Second reply")
            await emit("bot-llm-stopped")
            if mode == "late":
                await emit("bot-interrupted")

    bot.client.play.side_effect = play
    monkeypatch.setattr("agent_studio.providers.synthesize", AsyncMock(return_value="first"))
    monkeypatch.setattr("agent_studio.adapters.synthesize", AsyncMock(return_value="second"))
    pair = {"text": "first", "interrupt": "second", "after_ms": 0 if mode == "unconfirmed" else 10}
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        if slow:
            tasks.create_task(delayed_speech())
        events = [e.model_dump() async for e in bot.turn(pair)]
    assert played == ["first", "second"]
    if not missed and not slow:
        [completed] = [e for e in events if e["kind"] == "result"]
        assert completed["turns_back"] == 1
    signals = [e for e in events if e["kind"] == "interruption"]
    assert signals[0]["data"]["status"] == ("missed" if missed else "sent")
    assert [e["text"] for e in events[events.index(signals[0]) :] if e["kind"] == "agent"] == [
        "Second reply"
    ]
    rule = Check(kind="interruption", name="Report", turn=2, expect="reported")
    attempt = {"events": [dict(e, id=i, turn=2) for i, e in enumerate(signals, 1)]}
    result = await check(rule, attempt, False, None)
    assert result["outcome"] == ("pass" if mode == "reported" else "inconclusive")
    assert result["evidence"] == ([1, 2] if mode == "reported" else [1])
    rule.turn = 1
    assert (await check(rule, attempt, False, None))["outcome"] == "inconclusive"


@pytest.mark.parametrize("closed", [False, True])
async def test_live_clip_is_bound_to_speech_at_dispatch(closed):
    from unittest.mock import AsyncMock

    pytest.importorskip("pipecat")
    from pipecat.evals.events import EvalEventStream
    from pipecat.evals.results import EvalTrace

    bot = Pipecat("ws://localhost", audio=True, listen=True, live=True)
    bot.stream = EvalEventStream(bot_audio=True, trace=EvalTrace())
    bot.client = AsyncMock()
    pcm = base64.b64encode(b"ab" * 1600).decode()

    async def emit(kind):
        await bot.stream.append(bot.stream.rtvi_message_to_event({"type": kind}))

    async def play(audio):
        if bot.client.play.await_count == 1:
            await emit("bot-llm-started")
            await emit("bot-started-speaking")
        else:
            await emit("bot-interrupted")
            await emit("bot-llm-started")
            await bot.stream.append({"type": "response", "text": "Corrected"})

    bot.client.play.side_effect = play
    events = []
    async with asyncio.timeout(4):
        async for event in bot.turn({"pcm": pcm}):
            if isinstance(event, dict):
                if event["window"]:
                    clip = {**event, "pcm": pcm, "duration_ms": 100}
                    await bot.interrupt(clip)
                    await bot.interrupt(clip)
                    if closed:
                        # Stop after queueing, before the driver gets to the send.
                        await emit("bot-stopped-speaking")
                        await bot.stream.append({"type": "response", "text": "Original"})
                continue
            events.append(event)
    assert bot.client.play.await_count == (1 if closed else 2)
    assert events[-1].text == ("Original" if closed else "Corrected")
    assert [e.data["status"] for e in events[:-1]] == ([] if closed else ["sent", "reported"])
    assert bot.window is None and bot.clip is None
    assert pcm not in str(bot.stream.events_seen)


async def test_live_worker_reserves_one_send_and_releases_it_on_close(monkeypatch):
    worker = VoiceProcess("ws://localhost", audio=True)
    worker.set_window("first")
    sent = asyncio.Event()

    async def write(item):
        assert item["window"] == "first"
        sent.set()

    monkeypatch.setattr(worker, "write", write)
    delivery = asyncio.create_task(worker.interrupt("first", {}))
    await asyncio.wait_for(sent.wait(), 1)
    assert not await worker.interrupt("first", {})
    worker.set_window("next")
    assert not await delivery
    assert not await worker.interrupt("first", {})
    await worker.close()
    assert worker.window is None


@pytest.mark.parametrize("error,expected", [("timeout", TimeoutError), (True, ConnectionError)])
async def test_voice_worker_failure_preserves_timeout_without_details(monkeypatch, error, expected):
    from unittest.mock import AsyncMock

    worker = VoiceProcess("ws://localhost")
    monkeypatch.setattr(worker, "write", AsyncMock())
    monkeypatch.setattr(worker, "read", AsyncMock(return_value={"error": error, "text": "private"}))
    with pytest.raises(expected) as exc:
        await anext(worker.turn("Friday"))
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("completion", [{"result": {"sent": True}}, {}])
@pytest.mark.parametrize("tool_only", [False, True])
async def test_tool_can_finish_after_the_only_reply(completion, tool_only):
    from unittest.mock import AsyncMock

    pytest.importorskip("pipecat")
    from pipecat.evals.events import EvalEventStream
    from pipecat.evals.results import EvalTrace

    bot = Pipecat("ws://localhost", results=True)
    bot.stream = EvalEventStream(bot_audio=False, trace=EvalTrace())
    bot.client = AsyncMock()

    async def send(text):
        await bot.stream.append({"type": "llm_response", "text": "I'll send a reminder."})
        if tool_only:
            await bot.stream.append({"type": "llm_started"})
            await bot.stream.append({"type": "llm_response", "text": ""})
        await bot.stream.append(
            {"type": "function_call", "name": "send", "call_id": "1", "args": {}}
        )
        await bot.stream.append(
            {
                "type": "function_call_stopped",
                "name": "send",
                "args": {"tool_call_id": "1"},
                **completion,
            }
        )

    bot.client.send_text.side_effect = send
    async with asyncio.timeout(3):
        kinds = [event.kind async for event in bot.turn("Remind me")]
    assert kinds == ["agent", "tool"] + (["result"] if completion else [])


async def test_spoken_timing_stays_with_its_reply(monkeypatch):
    import time
    from collections import deque
    from unittest.mock import AsyncMock

    pytest.importorskip("pipecat")
    from pipecat.evals import client

    monkeypatch.setattr(client.EvalClient, "start", AsyncMock())
    monkeypatch.setattr(client.EvalClient, "handshake", AsyncMock())
    monkeypatch.setenv("STUDIO_STT_MODEL", "fixture")

    async def prepare(_):
        await asyncio.sleep(0.02)
        return BytesIO()

    async def transcribe(segment):
        if segment == b"interrupted":
            bot.stream.input_sent()
        await asyncio.sleep(0.03)
        return segment.decode()

    monkeypatch.setattr("agent_studio.providers.synthesize", prepare)
    monkeypatch.setattr("agent_studio.providers.transcribe", transcribe)
    bot = Pipecat("ws://localhost", audio=True, listen=True)
    await bot.start()
    speech = bot.client._bot_stt
    starts = deque()
    client._tag_bot_segments(speech, starts)

    async def recognize(text, started=None):
        starts.append(started if started is not None else time.monotonic())
        async for frame in speech.run_stt(text.encode()):
            await speech.push_frame(frame)

    async def report(kind):
        await bot.stream.append(bot.stream.rtvi_message_to_event({"type": kind}))

    async def play(_):
        # The interrupt happens during recognition or before a queued clip reaches STT.
        await recognize("interrupted")
        assert not bot.stream.segments
        await report("bot-started-speaking")
        previous = time.monotonic()
        bot.stream.input_sent()
        tail = time.monotonic()
        await report("bot-stopped-speaking")
        await report("bot-started-speaking")
        await report("bot-stopped-speaking")
        # Pipecat discards both before they can become a response.
        await recognize("first", previous)
        await recognize("first", tail)
        assert not bot.stream.segments
        # Queue all replies before the caller sees any of them.
        for text in ("stale", "first", "second", "third and fourth"):
            if text == "first":
                await report("bot-llm-started")
            for part in text.split(" and "):
                await recognize(part)
            await bot.stream.bot_turn_stopped(text)
        # Two in-flight recognitions with the same words have no unique timing.
        for _ in range(2):
            await recognize("same")
        await bot.stream.bot_turn_stopped("same")
        # Recognition 3 can finish before Pipecat closes the second reply.
        await recognize("same")
        await bot.stream.bot_turn_stopped("same")
        await bot.stream.bot_turn_stopped("same")

    monkeypatch.setattr(bot.client, "play", play)
    replies = [e async for e in bot.turn("hello")]
    assert [e.text for e in replies] == [
        "first",
        "second",
        "third and fourth",
        "same",
        "same",
        "same",
    ]
    first, second = [e.data["voice_timing"] for e in replies[:2]]
    assert first["caller_prepare_ms"] >= 15
    assert second["caller_prepare_ms"] is None
    for timing in (first, second):
        assert timing["definition"] == "pcm-observed-v1"
        assert timing["clock"] == "worker-monotonic"
        assert timing["recognition_ms"] >= 25
        assert timing["caller_end_to_first_audio_ms"] is None
        assert timing["reply_packet_span_ms"] is None
        assert timing["reply_end_to_recognition_ms"] is None
    assert all(event.data == {"source": "audio"} for event in replies[2:])
    again = [e async for e in bot.turn("next")]
    assert again[0].data["voice_timing"]["recognition_ms"] >= 25


@pytest.fixture
async def speaking_bot(monkeypatch):
    from unittest.mock import AsyncMock

    pytest.importorskip("pipecat")
    from pipecat.evals.client import EvalClient

    monkeypatch.setattr(EvalClient, "start", AsyncMock())
    monkeypatch.setattr(EvalClient, "handshake", AsyncMock())
    monkeypatch.setattr("agent_studio.adapters.speak", AsyncMock())
    bot = Pipecat("ws://localhost", audio=True, listen=True)
    await bot.start()
    return bot, bot.client._transport().input()


async def queue_audio(inbound, sample=b"\x01\x08"):
    from importlib.metadata import version

    from pipecat.frames.frames import InputAudioRawFrame

    if version("pipecat-ai") != "1.19.0":
        pytest.skip("The buffer observer is specific to Pipecat 1.19.0")
    await inbound.push_audio_frame(InputAudioRawFrame(sample * 640, 16000, 1))


async def test_quiet_packets_do_not_extend_the_turn(speaking_bot):
    bot, inbound = speaking_bot
    first = True

    async def next_event(_):
        nonlocal first
        if first:
            first = False
            return {"type": "response", "text": "Friday"}
        assert not inbound._bot_pcm, "A quiet packet extended the turn"
        await queue_audio(inbound, b"\x04\x00")
        raise TimeoutError

    bot.stream.next_any = next_event
    assert [e.text async for e in bot.turn("When?")] == ["Friday"]


@pytest.mark.parametrize("pause", ["speaking", "buffered", "between_polls"])
async def test_pause_in_a_spoken_reply(pause, speaking_bot):
    bot, inbound = speaking_bot

    async def replies():
        if pause == "speaking":
            bot.stream.rtvi_message_to_event({"type": "bot-started-speaking"})
        yield {"type": "response", "text": "Friday"}
        if pause == "speaking":
            yield None
            bot.stream.rtvi_message_to_event({"type": "bot-stopped-speaking"})
        else:
            # The stop message can arrive ahead of the paced correction.
            await queue_audio(inbound)
            if pause == "buffered":
                inbound._bot_pcm[:0] = bytes(96_000)  # Three quiet seconds before speech.
                yield None
            inbound._bot_pcm[:] = bytes(1280)
        # The last frame has left the buffer but voice detection has not caught up.
        yield None
        yield {"type": "response", "text": "Correction, Monday"}
        yield None

    events = replies()

    async def next_event(_):
        if (event := await anext(events)) is None:
            raise TimeoutError
        return event

    bot.stream.next_any = next_event
    assert [e.text async for e in bot.turn("When?")] == ["Friday", "Correction, Monday"]


@pytest.mark.parametrize(
    ("mode", "stop"),
    [
        ("spoken", None),
        ("restart", None),
        ("draft", None),
        ("draft", "early"),
        ("draft", "before_dispatch"),
        ("draft", "after_dispatch"),
    ],
)
async def test_queued_correction_precedes_missed_interruption(
    speaking_bot, monkeypatch, mode, stop
):
    from unittest.mock import AsyncMock

    bot, inbound = speaking_bot
    append = bot.stream.append

    async def speech(state):
        await append(bot.stream.rtvi_message_to_event({"type": f"bot-{state}-speaking"}))

    if stop:
        await append({"type": "llm_started"})
        await speech("started")
    await append({"type": "response", "text": "Friday"})

    async def finish_speaking():
        await asyncio.sleep(0.25)
        await speech("stopped")
        await append({"type": "response", "text": "Correction, Monday"})

    async def correction():
        if mode != "spoken":
            await append({"type": "llm_started"})
        if mode == "restart":
            await speech("started")
            tasks.create_task(finish_speaking())
        else:
            kind = "llm_response" if mode == "draft" else "response"
            await append({"type": kind, "text": "Correction, Monday"})

    async def dispatch(event):
        if event["type"] == "studio_dispatch" and stop == "before_dispatch":
            await speech("stopped")
        await append(event)
        if event["type"] == "studio_dispatch":
            bot.stream.append = append
            if stop == "after_dispatch":
                await speech("stopped")
            await queue_audio(inbound)
            inbound._bot_pcm.clear()
            await correction()

    async def play(_):
        await append({"type": "response", "text": "Understood"})

    if stop == "early":
        await speech("stopped")
        await correction()
    else:
        bot.stream.append = dispatch
    bot.client.play = AsyncMock(side_effect=play)
    monkeypatch.setattr("agent_studio.adapters.synthesize", AsyncMock(return_value=b"follow-up"))
    pair = {"text": "When?", "interrupt": "Thanks", "after_ms": 100}
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        events = [e async for e in bot.turn(pair)]
    bot.client.play.assert_awaited_once_with(b"follow-up")
    expected = "generated" if mode == "draft" else "agent"
    assert [e.kind for e in events] == ["agent", expected, "interruption", "agent"]
    assert events[1].text == "Correction, Monday"
    assert events[2].data["status"] == "missed"


@pytest.mark.parametrize("supported", [True, False])
async def test_wire_packets_match_the_recognized_clip(monkeypatch, supported):
    import time
    from importlib.metadata import version
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from websockets import State

    pytest.importorskip("pipecat")
    from pipecat.audio.utils import pcm_to_wav
    from pipecat.evals.client import EvalClient
    from pipecat.frames.frames import InterruptionFrame, OutputAudioRawFrame, TTSStoppedFrame

    if not supported:
        monkeypatch.setattr("agent_studio.adapters.version", lambda _: "1.19.1")
    now = time.monotonic() - 1
    monkeypatch.setattr("agent_studio.pipecat_timing.monotonic", lambda: now)

    monkeypatch.setattr(EvalClient, "start", AsyncMock())
    monkeypatch.setattr(EvalClient, "handshake", AsyncMock())
    monkeypatch.setenv("STUDIO_STT_MODEL", "fixture")
    monkeypatch.setattr("agent_studio.providers.transcribe", AsyncMock(return_value="Friday"))
    bot = Pipecat("ws://localhost", audio=True, listen=True)
    await bot.start()
    transport = bot.client._transport()
    output = transport.output()
    silence = bytes(1280)
    output._sample_rate = 16000
    pushed = asyncio.Event()

    @output.event_handler("on_before_push_frame")
    async def observe(_, frame):
        if isinstance(frame, OutputAudioRawFrame):
            pushed.set()
            # Hold the sender here until drain cancels it, before its next tick.
            await asyncio.Future()

    async def drain(*, failed=False, connected=True, next_input=False):
        nonlocal now

        async def write(message):
            if next_input:
                bot.stream.input_sent()
                output._pending.extend(last)
                await output.push_frame(TTSStoppedFrame())
            if failed:
                raise OSError()

        send = AsyncMock(side_effect=write)
        output._session._websocket = SimpleNamespace(
            send=send, state=State.OPEN if connected else State.CLOSED
        )
        output._pending.extend(first)
        await output.push_frame(TTSStoppedFrame())
        now += 0.060
        pushed.clear()
        output._send_task = asyncio.create_task(output._send_task_handler())
        try:
            await asyncio.wait_for(pushed.wait(), 1)
        finally:
            output._send_task.cancel()
            await asyncio.gather(output._send_task, return_exceptions=True)
        assert output._pending == (last if next_input else b"")
        assert send.await_count == int(connected)

    first, last = b"\x01\x08" * 640, b"\x02\x09" * 640

    async def packet(data, rate=16000):
        (frame,) = await transport._params.serializer.deserialize(
            json.dumps(
                {
                    "label": "rtvi-ai",
                    "type": "eval-bot-audio",
                    "data": {"audio": base64.b64encode(data).decode(), "sampleRate": rate},
                }
            )
        )
        return frame.audio

    async def recognize(samples):
        wav = pcm_to_wav(samples, 16000)
        async for result in bot.client._bot_stt.run_stt(wav):
            return result.result

    bot.stream.input_sent()
    await drain()
    await packet(silence)
    now += 0.030
    await packet(first)
    now += 0.040
    await packet(last)
    now += 0.050
    await packet(silence)
    timing = await recognize(silence + first + silence + last + silence)
    if not supported or version("pipecat-ai") != "1.19.0":
        assert set(timing) == {"recognition_ms"}
        return
    assert timing["caller_end_to_first_audio_ms"] == 30
    assert timing["reply_packet_span_ms"] == 40
    assert timing["reply_end_to_recognition_ms"] >= 870
    assert set(await recognize(silence + first + last)) == {"recognition_ms"}

    bot.stream.input_sent()
    await packet(first)
    await packet(last)
    # A second reply already in the playout buffer makes the first clip ambiguous.
    assert set(await recognize(first)) == {"recognition_ms"}
    bot.stream.input_sent()
    await packet(last)
    await drain()
    timing = await recognize(last)
    assert timing["caller_end_to_first_audio_ms"] is None
    assert timing["reply_packet_span_ms"] == 0

    bot.stream.input_sent()
    await packet(first)
    await output.push_frame(InterruptionFrame())
    assert set(await recognize(first)) == {"recognition_ms"}

    for failure in ({"failed": True}, {"connected": False}):
        bot.stream.input_sent()
        await drain(**failure)
        now += 0.020
        await packet(first)
        assert (await recognize(first)).get("caller_end_to_first_audio_ms") is None

    bot.stream.input_sent()
    await packet(first)
    await transport._params.serializer.deserialize(
        json.dumps({"label": "rtvi-ai", "type": "bot-interrupted", "data": {}})
    )
    await packet(last)
    assert set(await recognize(first + last)) == {"recognition_ms"}

    bot.stream.input_sent()
    await drain(next_input=True)
    now += 0.030
    await packet(first)
    assert (await recognize(first))["caller_end_to_first_audio_ms"] is None

    # Converting to 16 kHz can spill samples from the reply into a silent packet.
    bot.stream.input_sent()
    clip = await packet(b"\0\x15" * 480, 24000)
    now += 0.020
    clip += await packet(bytes(960), 24000)
    assert (await recognize(clip))["reply_packet_span_ms"] == 0

    bot.stream.input_sent()
    await packet(first)
    monkeypatch.setattr(
        "pipecat.evals.serializer.EvalClientSerializer._resample", AsyncMock(return_value=b"")
    )
    await packet(last, 24000)
    assert set(await recognize(first)) == {"recognition_ms"}
