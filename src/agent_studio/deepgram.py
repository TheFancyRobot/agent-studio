"""Operator-provided Deepgram Voice Agent settings. Never part of a scenario."""

import asyncio
import json
import re
from pathlib import Path

from websockets.exceptions import ConnectionClosedOK

ENDPOINT = "wss://agent.deepgram.com/v1/agent/converse"
KEEPALIVE = 8


def settings(filename, key):
    path = Path(filename)
    if not path.is_absolute() or not re.fullmatch(r"[!-~]{1,4096}", key):
        raise ValueError(
            "Set STUDIO_DEEPGRAM_AGENT_SETTINGS to an absolute path and supply STUDIO_DEEPGRAM_AGENT_KEY"
        )
    try:
        if not path.is_file():
            raise ValueError
        with path.open("rb") as f:
            raw = f.read(131073)
        if len(raw) > 131072:
            raise ValueError
        config = json.loads(raw)
        json.dumps(config, allow_nan=False)
        audio, agent = config["audio"], config["agent"]
        receive, send = audio["input"], audio["output"]
        rate = receive["sample_rate"]
        if config["type"] != "Settings" or not isinstance(agent, dict) or not agent:
            raise ValueError
        greeting = agent.get("greeting", "")
        if not isinstance(greeting, str):
            raise TypeError
        if (
            type(rate) is not int
            or rate not in (8000, 16000, 24000, 48000)
            or type(send["sample_rate"]) is not int
            or rate != send["sample_rate"]
            or receive["encoding"] != "linear16"
            or send["encoding"] != "linear16"
            or send["container"] != "none"
        ):
            raise ValueError
    except (KeyError, TypeError, OSError, ValueError, RecursionError):
        raise ValueError(
            "Check Deepgram Settings JSON. Use matching linear16 rates and output container none."
        ) from None
    return config, rate, bool(greeting.strip())


async def configure(socket, config):
    async with asyncio.timeout(10):
        for expected in ("Welcome", "SettingsApplied"):
            while True:
                message = await socket.recv()
                if not isinstance(message, str):
                    raise ConnectionError("Unexpected audio during Deepgram setup")
                kind = json.loads(message).get("type")
                if kind == "Warning":
                    continue
                if kind != expected:
                    raise ConnectionError("Deepgram setup failed")
                break
            if expected == "Welcome":
                await socket.send(json.dumps(config))


async def packets(session):
    """Keep interactive and transcription pauses alive without injecting audio."""
    loop = asyncio.get_running_loop()
    session.last_sent = loop.time()
    while True:
        delay = session.last_sent + KEEPALIVE - loop.time()
        if delay <= 0:
            await session.socket.send('{"type":"KeepAlive"}')
            session.last_sent = loop.time()
            continue
        try:
            async with asyncio.timeout(delay):
                packet = await session.socket.recv()
        except TimeoutError:
            continue
        except ConnectionClosedOK:
            return
        if isinstance(packet, str):
            message = json.loads(packet)
            if message.get("type") == "AgentAudioDone" and session.started:
                session.audio_done = True
                session.changed.set()
            if message.get("type") == "Error":
                raise ConnectionError("Deepgram reported an error")
            if message.get("type") == "FunctionCallRequest" and any(
                fn.get("client_side") is not False for fn in message["functions"]
            ):
                raise ConnectionError("Client-side functions aren't supported")
            continue
        yield packet
