"""Operator-selected provider sessions. No credentials in event payloads."""

import asyncio
import base64
import json
import os
import tempfile
import wave
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

import httpx

from .sdk import Adapter, Event


class Hosted:
    def __init__(self, provider, field, agent, key, transport=None):
        self.provider = provider
        self.agent = {field: agent}
        self.session = None
        self.client = httpx.AsyncClient(
            base_url=f"https://api.{provider}.com"
            if provider == "retellai"
            else "https://api.vapi.ai",
            headers={"Authorization": f"Bearer {key}"},
            timeout=75,
            trust_env=False,
            transport=transport,
        )

    async def post(self, path, data):
        response = await self.client.post(path, json=data)
        response.raise_for_status()
        return response.json()

    async def start(self):
        if self.provider == "retellai":
            self.session = (await self.post("/create-chat", self.agent))["chat_id"]

    async def turn(self, text):
        if self.provider == "retellai":
            response = await self.post(
                "/create-chat-completion", {"chat_id": self.session, "content": text}
            )
            messages = response["messages"]
        else:
            payload = {**self.agent, "input": text, "stream": False}
            if self.session:
                payload["previousChatId"] = self.session
            response = await self.post("/chat", payload)
            self.session = response["id"]
            messages = response["output"]
        for message in messages:
            for call in message.get("tool_calls") or []:
                fn = call["function"]
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    args = json.loads(args)
                yield Event(kind="tool", name=fn["name"], data=args)
            if message.get("role") in {"assistant", "agent"} and message.get("content"):
                yield Event(kind="agent", text=message["content"])

    async def close(self):
        try:
            if self.provider == "retellai" and self.session:
                response = await self.client.patch("/end-chat/" + quote(self.session, safe=""))
                response.raise_for_status()
        finally:
            await self.client.aclose()


def hosted():
    entries = {}
    specs = [
        ("vapi", "vapi", "VAPI", "assistantId", "ASSISTANT"),
        ("vapi-squad", "vapi", "VAPI", "squadId", "SQUAD"),
        ("retell", "retellai", "RETELL", "agent_id", "AGENT"),
    ]
    for name, provider, prefix, field, kind in specs:
        if agent := os.getenv(f"STUDIO_{prefix}_{kind}_ID"):
            key = os.environ[f"STUDIO_{prefix}_KEY"]
            entries[name] = Adapter(
                lambda p=provider, f=field, a=agent, k=key: Hosted(p, f, a, k), "1"
            )
    return entries


async def synthesize(text):
    base = os.environ["STUDIO_TTS_URL"]
    if base.startswith("wyoming://"):
        from . import wyoming

        return await wyoming.synthesize(base, text, os.getenv("STUDIO_TTS_VOICE"))
    elif base == "apple":
        # macOS say needs a seekable file. Remove it before handing audio to Pipecat.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "turn.wav"
            args = ["say", "-o", str(path), "--file-format=WAVE", "--data-format=LEI16@16000"]
            if voice := os.getenv("STUDIO_TTS_VOICE"):
                args.extend(["-v", voice])
            proc = await asyncio.create_subprocess_exec(
                *args, stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            try:
                await proc.communicate(text.encode())
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode:
                raise ValueError("Speech synthesis failed")
            return BytesIO(path.read_bytes())
    else:
        key = os.getenv("STUDIO_TTS_KEY")
        async with httpx.AsyncClient(trust_env=False, timeout=45) as client:
            res = await client.post(
                base.rstrip("/") + "/audio/speech",
                headers={"Authorization": f"Bearer {key}"} if key else {},
                json={
                    "model": os.environ["STUDIO_TTS_MODEL"],
                    "voice": os.environ["STUDIO_TTS_VOICE"],
                    "input": text,
                    "response_format": "wav",
                },
            )
            res.raise_for_status()
            return BytesIO(res.content)


async def speak(client, text, boundary):
    if isinstance(text, dict):
        audio = BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "none"))
            wav.writeframes(base64.b64decode(text["pcm"], validate=True))
        audio.seek(0)
    else:
        audio = await synthesize(text)
    boundary()
    await client.play(audio)


async def transcribe(audio, transport=None):
    """Send one WAV segment to the operator's chosen recognition endpoint."""
    base = os.environ["STUDIO_STT_URL"]
    if base == "apple":
        from . import apple

        return await apple.recognize(
            os.environ["STUDIO_APPLE_HELPER"], os.environ["STUDIO_STT_MODEL"], audio
        )
    if base.startswith("wyoming://"):
        from . import wyoming

        return await wyoming.transcribe(base, audio, os.getenv("STUDIO_STT_MODEL"))
    key = os.getenv("STUDIO_STT_KEY")
    model = os.environ["STUDIO_STT_MODEL"]
    async with httpx.AsyncClient(timeout=45, trust_env=False, transport=transport) as client:
        if base == "deepgram":
            if not key:
                raise ValueError("Missing Deepgram key")
            result = await client.post(
                "https://api.deepgram.com/v1/listen",
                params={"model": model},
                content=audio,
                headers={"Authorization": f"Token {key}", "Content-Type": "audio/wav"},
            )
            result.raise_for_status()
            return result.json()["results"]["channels"][0]["alternatives"][0]["transcript"]
        result = await client.post(
            base.rstrip("/") + "/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            data={"model": model},
            files={"file": ("turn.wav", audio, "audio/wav")},
        )
        result.raise_for_status()
        return result.json()["text"]


def recognition_service():
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.services.settings import STTSettings
    from pipecat.services.stt_service import SegmentedSTTService
    from pipecat.utils.time import time_now_iso8601

    class Recognition(SegmentedSTTService):
        async def run_stt(self, audio):
            text = await transcribe(audio)
            if text.strip():
                yield TranscriptionFrame(text, "agent", time_now_iso8601())

    model = os.getenv("STUDIO_STT_MODEL")
    settings = (
        STTSettings(model=None, language=model)
        if os.getenv("STUDIO_STT_URL") == "apple"
        else STTSettings(model=model, language=None)
    )
    return Recognition(settings=settings)
