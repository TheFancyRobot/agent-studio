"""Caller-controlled turns for the OpenAI Realtime WebSocket API."""

import asyncio
import base64
import json
import re
from pathlib import Path

ENDPOINT = "wss://api.openai.com/v1/realtime"
RATE = 24000


def settings(filename, key):
    if not re.fullmatch(r"[!-~]{1,4096}", key):
        raise ValueError("Configure STUDIO_OPENAI_REALTIME_KEY")
    try:
        with Path(filename).open("rb") as stream:
            raw = stream.read(65537)
        profile = json.loads(raw)
        if len(raw) > 65536 or set(profile) - {"model", "instructions", "voice"}:
            raise ValueError
        model = profile["model"]
        voice = profile["voice"]
        instructions = profile["instructions"]
        if (
            not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", model)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", voice)
            or not isinstance(instructions, str)
            or not instructions.strip()
        ):
            raise ValueError
        instructions.encode("utf-8")
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        raise ValueError("Check the OpenAI Realtime model, voice and instructions file.") from None
    pcm = {"type": "audio/pcm", "rate": RATE}
    return ENDPOINT + "?model=" + model, {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "instructions": instructions,
            "output_modalities": ["audio"],
            "tools": [],
            "audio": {
                "input": {"format": pcm, "turn_detection": None},
                "output": {"format": pcm, "voice": voice},
            },
        },
    }


class Realtime:
    def __init__(self, session):
        self.session = session
        self.expected = False
        self.response = self.item = self.truncating = None
        self.cancelled = False

    async def send(self, kind, **data):
        await self.session.socket.send(json.dumps({"type": kind, **data}, ensure_ascii=False))

    async def configure(self):
        socket = self.session.socket
        async with asyncio.timeout(10):
            if json.loads(await socket.recv())["type"] != "session.created":
                raise ConnectionError("Realtime session unavailable")
            await socket.send(json.dumps(self.session.settings, ensure_ascii=False))
            while True:
                event = json.loads(await socket.recv())
                if event["type"] not in {"conversation.created", "rate_limits.updated"}:
                    break
            if event["type"] != "session.updated" or event["session"].get("tools"):
                raise ConnectionError("Realtime settings rejected")
            audio = event["session"]["audio"]
            if audio["input"].get("turn_detection") is not None or any(
                audio[role]["format"] != {"type": "audio/pcm", "rate": RATE}
                for role in ("input", "output")
            ):
                raise ConnectionError("Unexpected Realtime audio settings")

    async def commit(self):
        await self.send("input_audio_buffer.commit")
        self.expected = True
        await self.send("response.create")

    async def interrupt(self, elapsed):
        if not self.response or not self.item:
            raise ConnectionError("Realtime response already ended")
        self.cancelled = True
        item, index = self.item
        duration = min(elapsed, len(self.session.segment) * 500 // RATE)
        self.truncating = item, index, duration
        await self.send("response.cancel", response_id=self.response)
        await self.send(
            "conversation.item.truncate", item_id=item, content_index=index, audio_end_ms=duration
        )

    async def packets(self):
        async for raw in self.session.socket:
            event = json.loads(raw)
            kind = event["type"]
            if kind == "error" or kind.startswith(("response.function_call", "response.mcp_call")):
                raise ConnectionError("Realtime request failed")
            if kind == "conversation.item.truncated":
                if (
                    event["item_id"],
                    event["content_index"],
                    event["audio_end_ms"],
                ) != self.truncating:
                    raise ConnectionError("Unexpected Realtime truncation")
                self.truncating = None
            elif kind == "response.created":
                if not self.expected or self.response or self.truncating:
                    raise ConnectionError("Unexpected Realtime response")
                self.expected = False
                self.response = event["response"]["id"]
                self.item = None
            elif kind == "response.output_audio.delta":
                if not self.response or event["response_id"] != self.response:
                    raise ConnectionError("Unexpected Realtime audio")
                if self.cancelled:
                    continue
                item = event["item_id"], event["content_index"]
                if self.item and item != self.item:
                    raise ConnectionError("Unexpected Realtime item")
                self.item = item
                yield base64.b64decode(event["delta"], validate=True)
            elif kind == "response.done":
                result = event["response"]
                if not self.response or result["id"] != self.response:
                    raise ConnectionError("Unexpected Realtime completion")
                self.response = None
                if self.cancelled and result["status"] in {"cancelled", "completed"}:
                    self.cancelled = False
                    continue
                if result["status"] != "completed" or not self.session.started:
                    raise ConnectionError("Incomplete Realtime reply")
                self.session.finish_audio()
