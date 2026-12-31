"""ElevenLabs agent audio. Only locally transcribed PCM is grading evidence."""

import asyncio
import base64
import json
import re
from urllib.parse import parse_qs

import httpx

from .providers import HOSTED_ID, HostedTargetError, bounded_json

ENDPOINT = "wss://api.elevenlabs.io/v1/convai/conversation"
SIGN = "https://api.elevenlabs.io/v1/convai/conversation/get-signed-url"


async def agent_settings(agent, key):
    """Read the selected agent at launch. The paginated list omits its opening."""
    try:
        async with (
            asyncio.timeout(10),
            httpx.AsyncClient(trust_env=False) as client,
            client.stream(
                "GET",
                f"https://api.elevenlabs.io/v1/convai/agents/{agent}",
                headers={"xi-api-key": key, "Accept-Encoding": "identity"},
            ) as response,
        ):
            response.raise_for_status()
            data = await bounded_json(response, 8 * 1024 * 1024)
        if data["agent_id"] != agent or data.get("archived", False) is not False:
            raise ValueError
        # Agent details nest the archive flag, unlike list entries.
        platform = data.get("platform_settings", {})
        if not isinstance(platform, dict) or platform.get("archived", False) is not False:
            raise ValueError
        version_id = data.get("version_id")
        if version_id is not None and not re.fullmatch(HOSTED_ID, version_id):
            raise ValueError
        config = data["conversation_config"]
        first = config["agent"]["first_message"]
        conversation = config.get("conversation", {})
        if not isinstance(first, str) or not isinstance(conversation, dict):
            raise TypeError
        if conversation.get("text_only", False) is not False:
            raise HostedTargetError("This ElevenLabs agent is text only. Select a voice agent.")
        if "client_events" in conversation:
            events = conversation["client_events"]
            if (
                not isinstance(events, list)
                or "audio" not in events
                or "agent_response_complete" not in events
            ):
                raise HostedTargetError(
                    "Enable audio and agent_response_complete client events on the ElevenLabs agent."
                )
        if (
            config["asr"]["user_input_audio_format"] != "pcm_16000"
            or config["tts"]["agent_output_audio_format"] != "pcm_16000"
        ):
            raise HostedTargetError("Select 16 kHz PCM input and output for the ElevenLabs agent.")
        return bool(first.strip()), version_id
    except HostedTargetError:
        raise
    except (TimeoutError, httpx.HTTPError, ValueError, KeyError, TypeError, RecursionError):
        raise HostedTargetError(
            "Cannot verify the ElevenLabs agent and its greeting. Check read access and refresh targets."
        ) from None


async def address(agent, key, *, version_id=None):
    if not key:
        return f"{ENDPOINT}?agent_id={agent}"
    query = {"agent_id": agent}
    if version_id:
        # Traffic splits can route different versions to different greetings.
        query["version_id"] = version_id
    try:
        async with asyncio.timeout(10), httpx.AsyncClient(trust_env=False) as client:
            response = await client.get(SIGN, params=query, headers={"xi-api-key": key})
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
        if version_id and "version_id" in params and params["version_id"] != [version_id]:
            raise ValueError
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
        elif data["type"] in {"client_error", "client_tool_call", "error"} or (
            data["type"] == "mcp_tool_call"
            and data["mcp_tool_call"]["state"] == "awaiting_approval"
        ):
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


async def packets(session):
    from websockets.exceptions import ConnectionClosedOK

    interrupted = -1
    while True:
        try:
            data = await message(session.socket)
        except ConnectionClosedOK:
            return
        # Queued calls may ignore the first caller turn and send ordinary audio while on hold.
        if data["type"] == "queue_status" and data["queue_status_event"]["status"] != "admitted":
            raise ConnectionError("ElevenLabs call queued. Retry after capacity is available.")
        if data["type"] == "interruption":
            cutoff = data["interruption_event"]["event_id"]
            if type(cutoff) is not int:
                raise ConnectionError("Invalid interruption event")
            interrupted = max(interrupted, cutoff)
            if session.eleven_first is not None and session.eleven_first <= interrupted:
                # Invalidate buffered audio even if the recognizer is already reading it.
                if session.window:
                    session.window = session.clip = None
                    session.close_window = True
                session.segment = bytearray()
                session.started = session.eleven_first = session.eleven_pending = None
                session.audio_done = False
                session.ambiguous = session.settling = False
                session.changed.set()
        elif data["type"] == "agent_response_complete":
            # Live streams can mark every chunk unfinished and close the response separately.
            number = data["agent_response_complete_event"]["event_id"]
            if type(number) is not int:
                raise ConnectionError("Invalid ElevenLabs completion event")
            if session.eleven_pending == number:
                session.eleven_pending = None
                session.finish_audio()
        elif data["type"] == "audio":
            event = data["audio_event"]
            number = event["event_id"]
            if type(number) is not int or type(event.get("is_final", False)) is not bool:
                raise ConnectionError("Invalid audio event")
            if number <= interrupted:
                continue
            chunk = base64.b64decode(event["audio_base_64"], validate=True)
            if session.segment is not None and not session.audio_done:
                if session.eleven_first is None:
                    session.eleven_first = number
                if "is_final" in event:
                    session.eleven_pending = None if event["is_final"] else number
                    # Start pacing even when the first chunk is silent.
                    session.changed.set()
            yield chunk
            if event.get("is_final"):
                session.finish_audio()
