import asyncio
import json
import os
import time
from importlib.metadata import entry_points, version
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from .providers import hosted, recognition_service, speak
from .sdk import Adapter, Event


class Demo:
    def __init__(self, fixed=False):
        self.fixed = fixed

    async def start(self):
        pass

    async def close(self):
        pass

    async def turn(self, text):
        await asyncio.sleep(0.25)
        if "move" in text.lower():
            yield Event(kind="agent", text="Of course. Which day would work best for you?")
        elif "when" in text.lower():
            yield Event(kind="agent", text="Your appointment is Thursday at 10 AM.")
        else:
            day = "Friday" if self.fixed and "friday" in text.lower() else "Thursday"
            yield Event(kind="tool", name="reschedule", data={"day": day, "time": "10:00"})
            await asyncio.sleep(0.15)
            yield Event(kind="result", name="reschedule", data={"saved": True, "day": day})
            yield Event(kind="agent", text=f"You're all set for {day} at 10 AM.")


class Model(BaseModel):
    url: str
    model: str
    key: str = ""

    def identity(self):
        return {
            "model": self.model,
            "host": urlsplit(self.url).hostname,
            "temperature": 0,
            "max_tokens": 512,
        }

    async def complete(self, messages, structured=False):
        payload = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": 512}
        if structured:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
            response = await client.post(
                self.url.rstrip("/") + "/chat/completions", json=payload, headers=headers
            )
            response.raise_for_status()
            reply = response.json()["choices"][0]["message"]["content"]
            if not isinstance(reply, str) or not reply.strip():
                raise ValueError("Empty completion")
            return reply.strip()


class Chat:
    def __init__(self, model):
        self.model = model
        self.messages = []

    async def start(self):
        pass

    async def close(self):
        pass

    async def turn(self, text):
        self.messages.append({"role": "user", "content": text})
        reply = await self.model.complete(self.messages)
        self.messages.append({"role": "assistant", "content": reply})
        yield Event(kind="agent", text=reply)


class Pipecat:
    def __init__(self, url, audio=False, listen=False):
        self.listen = listen
        self.audio = audio
        self.url = url
        self.client = None

    async def start(self):
        from pipecat.evals.client import EvalClient, EvalClientParams
        from pipecat.evals.events import EvalEventStream
        from pipecat.evals.results import EvalTrace

        trace = EvalTrace()
        self.stream = EvalEventStream(bot_audio=self.listen, trace=trace)
        self.client = EvalClient(
            self.url,
            params=EvalClientParams(
                report_level="arguments",
                user_audio=self.audio,
                bot_audio=self.listen,
                capture_bot_audio=self.listen,
            ),
            bot_stt=recognition_service() if self.listen else None,
            stream=self.stream,
            trace=trace,
        )
        await self.client.start()
        await self.client.handshake()

    async def close(self):
        if self.client:
            await self.client.stop()

    def boundary(self):
        self.stream.begin_turn()
        self.stream.drop_pending_bot_output("before caller turn")
        self.stream.input_sent()

    async def turn(self, text):
        if self.audio:
            await speak(self.client, text, self.boundary)
        else:
            self.boundary()
            await self.client.send_text(text)
        deadline = time.monotonic() + 60
        # An LLM stop is only an inference boundary. A short quiet window
        # collects follow-ups, but never expires while a known tool is running.
        quiet_at = None
        pending = 0
        while True:
            try:
                event = await self.stream.next_any(
                    min(quiet_at, deadline) if quiet_at else deadline
                )
            except TimeoutError:
                if quiet_at and quiet_at <= deadline:
                    if self.listen and not self.stream.bot_transcribed:
                        quiet_at = time.monotonic() + 0.25
                        continue
                    return
                raise
            kind = event["type"]
            if kind == "function_call":
                pending += 1
                quiet_at = None
                if event.get("name"):
                    yield Event(kind="tool", name=event["name"], data=event["args"])
            elif kind == "function_call_stopped":
                pending = max(0, pending - 1)
            elif kind == "llm_started":
                quiet_at = None
            elif kind == "user_transcription" and event.get("transcript"):
                yield Event(kind="recognition", text=event["transcript"])
            elif kind == "llm_response" and event["text"].strip():
                if self.listen:
                    yield Event(kind="generated", text=event["text"])
                else:
                    yield Event(kind="agent", text=event["text"])
                    if not pending:
                        quiet_at = time.monotonic() + 0.8
            elif (
                self.listen
                and kind == "response"
                and not event.get("stale")
                and event["text"].strip()
            ):
                yield Event(kind="agent", text=event["text"], data={"source": "audio"})
                if not pending:
                    quiet_at = time.monotonic() + 0.8


def configured_model(role):
    url = os.getenv(f"STUDIO_{role}_URL")
    if not url:
        return None
    validate_url(url, "https", "http")
    return Model(
        url=url, model=os.environ[f"STUDIO_{role}_MODEL"], key=os.getenv(f"STUDIO_{role}_KEY", "")
    )


def validate_url(url, secure, local):
    parsed = urlsplit(url)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise ValueError("Use a base URL without credentials, query or fragment")
    if parsed.scheme != secure and not (
        parsed.scheme == local and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("Only loopback may use an unencrypted connection")


def adapters():
    registry = {
        "demo": Adapter(Demo, "1", tools_visible=True, tool_policy="mock"),
        "demo-fixed": Adapter(lambda: Demo(True), "2", tools_visible=True, tool_policy="mock"),
    }
    if model := configured_model("TARGET"):
        registry["chat"] = Adapter(lambda: Chat(model), json.dumps(model.identity()))
    if url := os.getenv("STUDIO_PIPECAT_URL"):
        from .voice_worker import VoiceProcess

        validate_url(url, "wss", "ws")
        registry["pipecat"] = Adapter(lambda: VoiceProcess(url), version("pipecat-ai"))
        if tts := os.getenv("STUDIO_TTS_URL"):
            if tts != "apple":
                validate_url(tts, "https", "http")
            registry["pipecat-audio"] = Adapter(
                lambda: VoiceProcess(url, True), version("pipecat-ai"), mode="audio"
            )
            if stt := os.getenv("STUDIO_STT_URL"):
                if stt != "deepgram":
                    validate_url(stt, "https", "http")
                if not os.getenv("STUDIO_STT_MODEL") or (
                    stt == "deepgram" and not os.getenv("STUDIO_STT_KEY")
                ):
                    raise ValueError("Set STUDIO_STT_MODEL and any required recognition key")
                registry["pipecat-speech"] = Adapter(
                    lambda: VoiceProcess(url, True, True), version("pipecat-ai"), mode="audio"
                )
    registry.update(hosted())
    for name in filter(None, os.getenv("STUDIO_PLUGINS", "").split(",")):
        matches = list(entry_points(group="agent_studio.targets", name=name))
        if len(matches) != 1 or name in registry:
            raise ValueError(f"Duplicate or unavailable plugin {name}")
        adapter = matches[0].load()()
        if not isinstance(adapter, Adapter) or adapter.api != 1:
            raise ValueError(f"Incompatible plugin {name}")
        registry[name] = adapter
    return registry
