import asyncio
import base64
import json
import wave

import pytest
from websockets.asyncio.server import serve

from agent_studio.adapters import Pipecat
from agent_studio.voice_worker import VoiceProcess


@pytest.mark.parametrize("audio", [True, False])
async def test_pipecat(audio, monkeypatch):
    async def speech(text, path):
        with wave.open(str(path), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", "none"))
            f.writeframes(bytes([8, 9]) * 3200)

    monkeypatch.setattr("agent_studio.providers.synthesize", speech)
    pytest.importorskip("pipecat")

    async def target(ws):
        async def send_event(kind, **data):
            await ws.send(json.dumps({"label": "rtvi-ai", "type": kind, "data": data, "id": "1"}))

        replied = False
        async for msg in ws:
            item = json.loads(msg)
            if item["type"] == "client-ready":
                await send_event("bot-ready", version="1.0.0", config=[])
            if item["type"] == "send-text" or (
                item["type"] == "raw-audio"
                and any(base64.b64decode(item["data"]["base64Audio"]))
                and not replied
            ):
                assert (item["type"] == "raw-audio") == audio
                replied = True
                await send_event("bot-llm-started")
                await send_event(
                    "llm-function-call-in-progress",
                    function_name="book",
                    arguments={"day": "Friday"},
                    tool_call_id="test",
                )
                await send_event(
                    "bot-llm-text", text="Friday" if audio else item["data"]["content"]
                )
                await send_event("bot-llm-stopped")

    async with serve(target, "127.0.0.1", 0) as server:
        agent = (Pipecat if audio else VoiceProcess)(
            f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}", audio
        )
        try:
            async with asyncio.timeout(15):
                await agent.start()
                events = [event async for event in agent.turn("Friday")]
                assert events[-1].text == "Friday"
                assert events[0].data["day"] == "Friday"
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
