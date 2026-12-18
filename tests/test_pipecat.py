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
