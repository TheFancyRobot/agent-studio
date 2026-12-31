"""Caller-controlled turns for the OpenAI Realtime WebSocket API."""

import asyncio
import base64
import json
import re
import time
from pathlib import Path
from uuid import uuid4

ENDPOINT = "wss://api.openai.com/v1/realtime"
RATE = 24000
INSTRUCTION_BYTES = 65536
VOICES = {"alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar"}


def audio_model(name):
    # Translation and transcription models use different session contracts.
    return re.fullmatch(
        r"gpt-realtime(?:-\d+(?:\.\d+)*)?(?:-mini)?(?:-\d{4}-\d{2}-\d{2})?", name, re.ASCII
    )


def settings(filename, key):
    if not re.fullmatch(r"[!-~]{1,4096}", key):
        raise ValueError("Configure STUDIO_OPENAI_REALTIME_KEY")
    try:
        path = Path(filename)
        if not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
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
    return configuration(model, voice, instructions)


def configuration(model, voice, instructions):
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
        self.cancel_ids = set()
        self.play_until = self.received = 0
        self.response = self.item = self.truncating = None
        self.cancelling = False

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
        # Wait for both acknowledgements before generating from the revised conversation.
        async with asyncio.timeout(10):
            while self.truncating or self.response:
                if self.session.reader.done():
                    self.session.reader.result()
                    raise ConnectionError("Missing Realtime interruption receipt")
                self.session.changed.clear()
                await self.session.changed.wait()
        self.cancelling = False
        await self.send("input_audio_buffer.commit")
        self.expected = True
        await self.send("response.create")

    async def interrupt(self):
        item, index = self.item
        remaining = max(0, self.play_until - time.monotonic())
        duration = max(0, int((self.received - remaining) * 1000))
        self.truncating = item, index, duration
        if self.response:
            self.cancelling = True
            cancel_id = uuid4().hex
            # A completed response can produce a late cancellation error on a later turn.
            self.cancel_ids.add(cancel_id)
            await self.send("response.cancel", event_id=cancel_id, response_id=self.response)
        await self.send(
            "conversation.item.truncate", item_id=item, content_index=index, audio_end_ms=duration
        )

    async def packets(self):
        async for raw in self.session.socket:
            event = json.loads(raw)
            kind = event["type"]
            if (
                kind == "error"
                and event["error"].get("event_id") in self.cancel_ids
                and event["error"].get("code") == "response_cancel_not_active"
            ):
                self.cancel_ids.remove(event["error"]["event_id"])
                continue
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
                self.session.changed.set()
            elif kind == "response.created":
                if not self.expected or self.response or self.truncating:
                    raise ConnectionError("Unexpected Realtime response")
                self.expected = False
                self.response = event["response"]["id"]
                self.item = None
                self.play_until = self.received = 0
            elif kind == "response.output_audio.delta":
                if not self.response or event["response_id"] != self.response:
                    raise ConnectionError("Unexpected Realtime audio")
                if self.cancelling:
                    continue
                item = event["item_id"], event["content_index"]
                if self.item and item != self.item:
                    raise ConnectionError("Unexpected Realtime item")
                self.item = item
                chunk = base64.b64decode(event["delta"], validate=True)
                duration = len(chunk) / (2 * RATE)
                # The server can finish generating before the last sample would play.
                self.play_until = max(self.play_until, time.monotonic()) + duration
                self.received += duration
                yield chunk
            elif kind == "response.done":
                result = event["response"]
                if not self.response or result["id"] != self.response:
                    raise ConnectionError("Unexpected Realtime completion")
                self.response = None
                if self.cancelling and result["status"] in {"cancelled", "completed"}:
                    self.session.changed.set()
                    continue
                if result["status"] != "completed" or not self.session.started:
                    raise ConnectionError("Incomplete Realtime reply")
                self.session.finish_audio()
