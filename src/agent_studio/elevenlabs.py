"""ElevenLabs agent audio. Only locally transcribed PCM is grading evidence."""

import asyncio
import base64
import json
from urllib.parse import parse_qs

import httpx

ENDPOINT = "wss://api.elevenlabs.io/v1/convai/conversation"
SIGN = "https://api.elevenlabs.io/v1/convai/conversation/get-signed-url"


async def address(agent, key):
    if not key:
        return f"{ENDPOINT}?agent_id={agent}"
    try:
        async with asyncio.timeout(10), httpx.AsyncClient(trust_env=False) as client:
            response = await client.get(
                SIGN, params={"agent_id": agent}, headers={"xi-api-key": key}
            )
            response.raise_for_status()
            url = response.json()["signed_url"]
        if (
            not isinstance(url, str)
            or not url.startswith(ENDPOINT + "?")
            or "#" in url
            or len(url) > 8192
        ):
            raise ValueError
        params = parse_qs(url.split("?", 1)[1], keep_blank_values=True, strict_parsing=True)
        signatures = params.get("conversation_signature", []) + params.get("token", [])
        if params.get("agent_id") != [agent] or len(signatures) != 1 or not signatures[0].strip():
            raise ValueError
        return url
    except (httpx.HTTPError, ValueError, TypeError, KeyError, RecursionError):
        raise ConnectionError("ElevenLabs authorization failed") from None


async def message(socket):
    while True:
        raw = await socket.recv()
        if not isinstance(raw, str):
            raise ConnectionError("Expected an ElevenLabs event")
        data = json.loads(raw)
        if data["type"] == "ping":
            await socket.send(
                json.dumps({"type": "pong", "event_id": data["ping_event"]["event_id"]})
            )
        elif data["type"] in {"client_tool_call", "error"}:
            raise ConnectionError("Unsupported tool or voice call error")
        else:
            return data


async def configure(socket):
    async with asyncio.timeout(10):
        await socket.send('{"type":"conversation_initiation_client_data"}')
        data = await message(socket)
        if data["type"] != "conversation_initiation_metadata":
            raise ConnectionError("Missing ElevenLabs audio settings")
        info = data["conversation_initiation_metadata_event"]
        if (
            info["user_input_audio_format"] != "pcm_16000"
            or info["agent_output_audio_format"] != "pcm_16000"
        ):
            raise ConnectionError("Select 16 kHz PCM input and output for the ElevenLabs agent")


async def packets(socket):
    from websockets.exceptions import ConnectionClosedOK

    interrupted = -1
    while True:
        try:
            data = await message(socket)
        except ConnectionClosedOK:
            return
        if data["type"] == "interruption":
            interrupted = max(interrupted, int(data["interruption_event"]["event_id"]))
        elif data["type"] == "audio":
            event = data["audio_event"]
            if int(event["event_id"]) > interrupted:
                yield base64.b64decode(event["audio_base_64"], validate=True)
