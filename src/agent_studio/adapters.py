import asyncio
import json
import os
import re
import time
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field, SecretStr

from .evaluation import InferenceError
from .plugins import check_plugin, entry_points, load_role
from .providers import hosted, profile_names, recognition_service, speak, synthesize
from .sdk import MAX_EVENT_SIZE, SDK_VERSION, Adapter, Event, Inference
from .verification import VOICE_TIMING_CLOCK, VOICE_TIMING_DEFINITION, VOICE_TIMING_STAGES


class Demo:
    def __init__(self, fixed=False, mocks=None):
        self.fixed = fixed
        self.mocks = mocks

    async def start(self):
        pass

    async def close(self):
        pass

    def decide(self, prefix, text):
        if text.casefold().strip(" .!") in {"yes", "please do", "go ahead", "yes please"}:
            text = prefix[-2].text
        return self.turn(text)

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
            result = self.mocks["reschedule"] if self.mocks else {"saved": True, "day": day}
            yield Event(kind="result", name="reschedule", data=result)
            if result.get("saved") is True:
                saved_day = result.get("day", day)
                saved_time = result.get("time", "10 AM")
                if all(isinstance(v, str) and v.strip() for v in (saved_day, saved_time)):
                    reply = f"You're all set for {saved_day} at {saved_time}."
                else:
                    reply = "The appointment was saved, but I couldn't confirm the time."
                yield Event(kind="agent", text=reply)
            else:
                yield Event(
                    kind="agent", text="I couldn't save that appointment. Please try another time."
                )


CLAUDE_VERSION = "2026-10-21"
JUDGMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "outcome": {"type": "string", "enum": ["pass", "fail", "inconclusive"]},
        "reason": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["outcome", "reason", "evidence"],
    "additionalProperties": False,
}


class Model(BaseModel):
    role: Literal["TARGET", "CALLER", "JUDGE"] = Field(exclude=True)
    url: str
    model: str
    key: SecretStr = Field(default=SecretStr(""), exclude=True)
    api: Literal["compatible", "azure", "openai", "anthropic"] = "compatible"

    def options(self):
        if self.api == "openai":
            return {"max_completion_tokens": 512}
        if self.api == "anthropic":
            return {"max_tokens": 512}
        return {"temperature": 0, "max_tokens": 512}

    def identity(self):
        identity = {"model": self.model, "host": urlsplit(self.url).hostname, **self.options()}
        if self.api == "anthropic":
            identity["anthropic_version"] = CLAUDE_VERSION
        return identity

    async def complete(self, messages, structured=False):
        payload = {"model": self.model, "messages": messages, **self.options()}
        key = self.key.get_secret_value()
        headers = {}
        if key:
            headers = (
                {"api-key": key} if self.api == "azure" else {"Authorization": f"Bearer {key}"}
            )
        route = "/chat/completions"
        if self.api == "anthropic":
            route = "/messages"
            headers["anthropic-version"] = CLAUDE_VERSION
            if messages[0]["role"] == "system":
                payload["system"] = messages[0]["content"]
                payload["messages"] = messages[1:]
            if structured:
                payload["output_config"] = {
                    "format": {"type": "json_schema", "schema": JUDGMENT_SCHEMA}
                }
        elif structured:
            payload["response_format"] = {"type": "json_object"}
        async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
            label = self.role.title()
            try:
                response = await client.post(
                    self.url.rstrip("/") + route, json=payload, headers=headers
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in (401, 403):
                    hint = "Check credentials and model access."
                elif status == 429:
                    hint = "Check quota and rate limits before retrying."
                elif status >= 500:
                    hint = "Check service availability before retrying."
                else:
                    hint = "Check the endpoint and model settings."
                raise InferenceError(f"{label} model returned HTTP {status}. {hint}") from None
            except httpx.TimeoutException:
                raise InferenceError(
                    f"{label} model timed out. Check the service before retrying."
                ) from None
            except httpx.ConnectError:
                raise InferenceError(
                    f"Cannot reach the {label.lower()} model. Check the endpoint and service."
                ) from None
            except httpx.RequestError:
                raise InferenceError(
                    f"Request to the {label.lower()} model failed. Check the service logs."
                ) from None
            try:
                return self._reply(response.json())
            except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
                raise InferenceError(
                    f"Incomplete or invalid reply from the {label.lower()} model. "
                    "Check the model and response format."
                ) from None

    def _reply(self, data):
        if self.api == "anthropic":
            if (
                not isinstance(data, dict)
                or data.get("stop_reason") != "end_turn"
                or data.get("role") != "assistant"
                or not isinstance(data.get("content"), list)
            ):
                raise ValueError("Incomplete completion")
            texts = []
            for block in data["content"]:
                if not isinstance(block, dict):
                    raise TypeError("Invalid response block")
                if block.get("type") == "text":
                    if not isinstance(block.get("text"), str):
                        raise TypeError("Invalid response text")
                    texts.append(block["text"])
                elif block.get("type") not in ("thinking", "redacted_thinking"):
                    raise ValueError("Unsupported response block")
            reply = "\n".join(texts)
        else:
            choice = data["choices"][0]
            if choice.get("finish_reason") in ("length", "content_filter"):
                raise ValueError("Incomplete completion")
            message = choice["message"]
            if self.api == "openai" and (
                message.get("role") != "assistant"
                or choice.get("finish_reason") != "stop"
                or message.get("refusal")
                or message.get("tool_calls")
            ):
                raise ValueError("Incomplete completion")
            reply = message["content"]
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError("Empty completion")
        reply.encode("utf-8")  # Reject lone JSON surrogates before saving evidence.
        return reply.strip()


@dataclass(frozen=True)
class PluginModel:
    name: str
    model: str
    provider: Inference

    def identity(self):
        return {"model": self.model, "plugin": self.name, "version": self.provider.version}

    async def complete(self, messages, structured=False):
        try:
            async with asyncio.timeout(90):
                reply = await self.provider.complete([dict(m) for m in messages], structured)
            if not isinstance(reply, str) or not reply.strip() or len(reply) > 64000:
                raise ValueError
            return reply.strip()
        except Exception:  # noqa: BLE001 - withhold third-party errors that may contain secrets
            raise ValueError("Inference plugin failed") from None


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


class PipecatResult(Event):
    kind: Literal["result"] = "result"
    turns_back: int = Field(strict=True, ge=0, le=49)


class Pipecat:
    def __init__(self, url, audio=False, listen=False, record_path=None, live=False, results=False):
        self.results = results
        self.live = live
        self.window = self.clip = None
        self.record_path = record_path
        self.listen = listen
        self.audio = audio
        self.url = url
        self.client = None

    async def start(self):
        from pipecat.audio.utils import is_silence
        from pipecat.evals.client import EvalClient, EvalClientParams
        from pipecat.evals.events import EvalEventStream
        from pipecat.evals.results import EvalTrace
        from pipecat.evals.session import EvalSessionParams

        audio = self.audio
        results = self.results
        packets = None
        client = EvalClient

        def has_speech(pcm):
            # Pipecat allocates two int32 arrays per check. Bound them for buffered replies.
            block = 64 * 1024
            return any(not is_silence(pcm[i : i + block]) for i in range(0, len(pcm), block))

        if self.listen and version("pipecat-ai") == "1.19.0":
            from .pipecat_timing import ReplyPackets

            packets = ReplyPackets()

            class TimedClient(EvalClient):
                def _transport(self):
                    transport = super()._transport()
                    transport._params.serializer = packets
                    inbound = transport.input()
                    self._stream.queued_audio = inbound._bot_pcm
                    push = inbound.push_audio_frame

                    async def received(frame):
                        # A short correction can enter and leave the queue between quiet checks.
                        if has_speech(frame.audio):
                            self._stream.draining = True
                        await push(frame)

                    inbound.push_audio_frame = received
                    packets.observe(transport.output())
                    return transport

            client = TimedClient
        speech = recognition_service(packets) if self.listen else None

        class StudioStream(EvalEventStream):
            last_final = None
            segments = 0
            queued_audio = b""

            @property
            def bot_transcribed(self):
                # The recognizer can finish a phrase while the bot is still speaking
                # or Pipecat is pacing the rest of a buffered reply into recognition.
                return (
                    super().bot_transcribed
                    and not self.bot_speaking
                    and not has_speech(self.queued_audio)
                )

            def input_sent(self):
                self.last_final = None
                self.segments = 0
                super().input_sent()
                if packets:
                    packets.begin(self.bot_speaking)

            def recognized(self, service, frame):
                # Pipecat tags transcripts with the audio start, even when STT runs later.
                start = getattr(frame, "segment_started_at", None)
                if start is not None and start >= max(
                    self.input_sent_at, self.talked_over_until or 0
                ):
                    self.segments += 1
                    self.sample = (
                        frame.text.strip(),
                        {k: frame.result.get(k) for k in VOICE_TIMING_STAGES[1:]},
                    )

            async def append(self, event):
                # More than one pending segment makes later matches ambiguous until the next send.
                if event["type"] == "response" and self.segments == 1:
                    text, timing = self.sample
                    if text == event["text"].strip():
                        event["timing"] = timing
                        self.segments = 0
                await super().append(event)

            def rtvi_message_to_event(self, message):
                match message:
                    case {"type": "user-input", "data": {"input_type": "transcription"} as data}:
                        text, final = data.get("text"), data.get("final")
                        if not isinstance(text, str) or not isinstance(final, bool):
                            return None
                        if final and text.strip():
                            stamp = data.get("timestamp")
                            if isinstance(stamp, str) and stamp.strip() and data == self.last_final:
                                return None
                            self.last_final = data
                            return super().rtvi_message_to_event(message)
                        if not audio:
                            return None
                        # Queue only a marker. Pipecat retains queued events in its trace.
                        self.partial_text = text.strip()[:8000]
                        self.partial_event = {"type": "studio_partial"}
                        return self.partial_event
                    case {"type": "llm-function-call-in-progress", "data": data}:
                        event = super().rtvi_message_to_event(message)
                        event["call_id"] = data.get("tool_call_id")
                        return event
                    case {"type": "llm-function-call-stopped", "data": data} if results:
                        event = super().rtvi_message_to_event(message)
                        if data.get("cancelled") is False and data.get("result") is not None:
                            event["result"] = data["result"]
                        return event
                    case _:
                        return super().rtvi_message_to_event(message)

        trace = EvalTrace()
        self.stream = StudioStream(bot_audio=self.listen, trace=trace)
        if speech:
            speech.add_event_handler("on_before_push_frame", self.stream.recognized)
        self.client = client(
            self.url,
            session_params=EvalSessionParams(record_path=self.record_path),
            params=EvalClientParams(
                report_level="full" if results else "arguments",
                user_audio=self.audio,
                bot_audio=self.listen,
                capture_bot_audio=self.listen,
            ),
            bot_stt=speech,
            stream=self.stream,
            trace=trace,
        )
        await self.client.start()
        await self.client.handshake()

    async def close(self):
        if self.client:
            await self.client.stop()

    def boundary(self):
        if self.stream.harness_error is not None:
            raise ConnectionError("Pipecat reported a session error")
        self.stream.begin_turn()
        self.stream.drop_pending_bot_output("before caller turn")
        self.stream.input_sent()

    async def interrupt(self, clip):
        if self.window and self.window == clip["window"] and self.clip is None:
            # Order the send after queued evidence without putting PCM in the trace.
            self.clip = clip
            await self.stream.append({"type": "studio_live", "window": self.window})

    async def turn(self, text):
        followup = prepare_ms = None
        delay = 0
        if self.audio:
            if isinstance(text, dict) and "interrupt" in text:
                # Prepare before the first send so synthesis never runs on the interruption timer.
                followup = await synthesize(text["interrupt"])
                delay = text["after_ms"] / 1000
                text = text["text"]
            prepare_ms = await speak(self.client, text, self.boundary)
        else:
            self.boundary()
            await self.client.send_text(text)
        deadline = time.monotonic() + 60
        # An LLM stop is only an inference boundary. A short quiet window
        # collects follow-ups, but never expires while a known tool is running.
        quiet_at = None
        self.stream.draining = False
        answered = False
        pending = {}
        interruptions = 0
        seen_calls = set()
        started = interrupt_at = dispatch = None
        followup_scheduled = False
        responding = False
        awaiting_report = False
        while True:
            wake = deadline if dispatch else min(interrupt_at or quiet_at or deadline, deadline)
            try:
                event = await self.stream.next_any(wake)
            except TimeoutError:
                if wake == deadline:
                    raise
                if interrupt_at is None:
                    if self.listen and not self.stream.bot_transcribed:
                        self.stream.draining = True
                    elif self.stream.draining:
                        # The last frame leaves the buffer before voice detection sees it.
                        self.stream.draining = False
                        quiet_at = time.monotonic() + 0.8
                        continue
                    if (
                        pending
                        or self.stream.draining
                        or ((followup is not None or self.live) and self.stream.bot_speaking)
                    ):
                        quiet_at = time.monotonic() + 0.25
                        continue
                    if followup is None:
                        self.window = self.clip = None
                        return
                    followup_scheduled = True
                # Drain earlier replies and tool events on their original turn, even at 0 ms.
                dispatch = {"type": "studio_dispatch"}
                await self.stream.append(dispatch)
                continue
            kind = event["type"]
            if kind == "harness_error":
                raise ConnectionError("Pipecat reported a session error")
            if kind == "studio_partial":
                if event is self.stream.partial_event:
                    text, self.stream.partial_text = self.stream.partial_text, ""
                    yield {"partial": text}
                continue
            if event is dispatch or kind == "studio_live":
                live = kind == "studio_live"
                if live and (self.clip is None or event["window"] != self.window):
                    continue
                dispatch = None
                overlap = live or interrupt_at is not None
                if overlap:
                    interrupt_at = None
                    if (
                        not self.stream.bot_speaking
                        or self.stream.latest_event_times.get("bot_started_speaking") != started
                    ):
                        continue
                elif self.listen and (self.stream.draining or not self.stream.bot_transcribed):
                    self.stream.draining = True
                    continue
                elif (
                    pending
                    or quiet_at is None
                    or quiet_at > time.monotonic()
                    or self.stream.bot_speaking
                ):
                    continue
                elapsed = round((time.monotonic() - started) * 1000) if overlap else None
                data = {"status": "sent" if overlap else "missed", "elapsed_ms": elapsed}
                if live:
                    data["duration_ms"] = self.clip["duration_ms"]
                    await speak(self.client, self.clip, self.stream.input_sent)
                    self.window = self.clip = None
                    started = None
                    responding = False
                else:
                    self.stream.input_sent()
                    await self.client.play(followup)
                followup = None
                followup_scheduled = False
                interruptions += 1
                prepare_ms = None
                answered = False
                awaiting_report = overlap
                quiet_at = None
                deadline = time.monotonic() + 60
                yield Event(
                    kind="interruption",
                    text=f"Caller sent {elapsed} ms into the reply."
                    if overlap
                    else "Missed the speaking window. Sent as a regular turn.",
                    data=data,
                )
                continue
            if kind == "bot_started_speaking" and self.live and responding:
                started = self.stream.latest_event_times[kind]
                self.clip = None
                self.window = uuid4().hex
                yield {"window": self.window}
            elif (
                kind == "bot_started_speaking"
                and responding
                and followup is not None
                and not followup_scheduled
            ):
                followup_scheduled = True
                started = self.stream.latest_event_times[kind]
                interrupt_at = started + delay
            elif kind in ("bot_stopped_speaking", "bot_interrupted", "user_started_speaking"):
                interrupt_at = None
                if self.window:
                    self.window = self.clip = None
                    yield {"window": None}
                if kind == "bot_interrupted" and awaiting_report:
                    awaiting_report = False
                    yield Event(
                        kind="interruption",
                        text="Target reported an interruption.",
                        data={"status": "reported"},
                    )
            elif kind == "function_call":
                call_id = event.get("call_id")
                if not isinstance(call_id, str) or not call_id or call_id in seen_calls:
                    continue
                seen_calls.add(call_id)
                pending[call_id] = (event.get("name"), interruptions)
                if event.get("name"):
                    yield Event(kind="tool", name=event["name"], data=event["args"])
            elif kind == "function_call_stopped":
                call_id = event["args"]["tool_call_id"]
                if (
                    not isinstance(call_id, str)
                    or call_id not in pending
                    or pending[call_id][0] != event.get("name")
                ):
                    continue
                name, origin = pending.pop(call_id)
                if not pending and quiet_at is not None:
                    quiet_at = max(quiet_at, time.monotonic() + 0.8)
                if name and "result" in event:
                    value = event["result"]
                    result = PipecatResult(
                        name=name,
                        turns_back=interruptions - origin,
                        data=value if isinstance(value, dict) else {"value": value},
                    )
                    if len(json.dumps(result.model_dump(exclude={"turns_back"}))) > MAX_EVENT_SIZE:
                        result.data = {}
                        result.text = "Tool result exceeded the event size limit."
                    yield result
            elif kind == "llm_started":
                responding = True
                awaiting_report = False
                # A scheduled interruption still needs its quiet fallback if speech stops.
                if not followup_scheduled:
                    quiet_at = None
            elif kind == "user_transcription" and event.get("transcript"):
                yield Event(kind="recognition", text=event["transcript"])
            elif kind == "llm_response":
                if event["text"].strip():
                    if self.listen:
                        yield Event(kind="generated", text=event["text"])
                        continue
                    answered = True
                    yield Event(kind="agent", text=event["text"])
                # A tool-only inference can follow the only reply to this caller.
                if answered:
                    # Allow speech to start after the model has finished generating.
                    quiet_at = time.monotonic() + (
                        3 if (self.live or followup is not None) and started is None else 0.8
                    )
            elif (
                self.listen
                and kind == "response"
                and not event.get("stale")
                and event["text"].strip()
            ):
                answered = True
                data = {"source": "audio"}
                if "timing" in event:
                    data["voice_timing"] = {
                        "definition": VOICE_TIMING_DEFINITION,
                        "clock": VOICE_TIMING_CLOCK,
                        "caller_prepare_ms": prepare_ms,
                        **event["timing"],
                    }
                prepare_ms = None
                self.stream.draining = not self.stream.bot_transcribed
                yield Event(kind="agent", text=event["text"], data=data)
                quiet_at = time.monotonic() + 0.8


def configured_model(role):
    prefix = f"STUDIO_{role}_"
    endpoint = os.getenv(prefix + "URL")
    source = os.getenv(prefix + "KEY_SOURCE", "environment")
    if role in {"JUDGE", "CALLER"} and (name := os.getenv(prefix + "PLUGIN")):
        if source != "environment" or any(
            os.getenv(prefix + key) for key in ("URL", "MODEL", "KEY")
        ):
            raise ValueError(f"Choose either {prefix}PLUGIN or model settings")
        return load_role(name, "judge" if role == "JUDGE" else "simulator")
    if source == "workspace":
        if os.getenv(prefix + "KEY"):
            raise ValueError(f"Unset {prefix}KEY before selecting workspace storage")
        return None
    if source != "environment":
        raise ValueError(f"Use environment or workspace for {prefix}KEY_SOURCE")
    if not endpoint:
        return None
    model = os.getenv(prefix + "MODEL", "").strip()
    key = os.getenv(prefix + "KEY", "")
    if not model:
        raise ValueError(f"Configure {prefix}MODEL for this endpoint")
    if endpoint.startswith("plugin:"):
        name = endpoint.removeprefix("plugin:")
        if key:
            raise ValueError(f"Unset {prefix}KEY and use the plugin's own configuration")
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name):
            raise ValueError("Invalid inference plugin name")
        matches = list(entry_points(group="agent_studio.inference", name=name))
        if len(matches) != 1:
            raise ValueError(f"Duplicate or unavailable inference plugin {name}")
        release = check_plugin(matches[0], name, "inference")
        try:
            provider = matches[0].load()(role=role, model=model)
        except Exception:  # noqa: BLE001 - withhold third-party errors that may contain secrets
            raise ValueError(f"Cannot load inference plugin {name}") from None
        if (
            not isinstance(provider, Inference)
            or type(provider.api) is not int
            or provider.api != SDK_VERSION
            or (release is not None and provider.version != release)
            or not callable(provider.complete)
            or not isinstance(provider.version, str)
            or not re.fullmatch(r"[A-Za-z0-9._+-]{1,64}", provider.version)
        ):
            raise ValueError(f"Incompatible inference plugin {name}")
        return PluginModel(name, model, provider)
    if endpoint == "ollama":
        if key:
            raise ValueError(f"Unset {prefix}KEY or use an explicit authenticated endpoint")
        return Model(role=role, url="http://127.0.0.1:11434/v1", model=model)
    if endpoint.partition(":")[0].lower() in {"http", "https"}:
        validate_http_endpoint(endpoint)
        return Model(role=role, url=endpoint, model=model, key=SecretStr(key))
    provider = preset_model(role, endpoint)
    if not key.strip():
        raise ValueError(f"Configure {prefix}KEY for this provider")
    return provider.model_copy(update={"key": SecretStr(key)})


def preset_model(role, endpoint, model=None):
    prefix = f"STUDIO_{role}_"
    if model is None:
        model = os.getenv(prefix + "MODEL", "").strip()
    if not model:
        raise ValueError(f"Configure {prefix}MODEL for this provider")
    api = "compatible"
    if endpoint in {"openai", "anthropic"}:
        api = endpoint
        url = (
            "https://api.openai.com/v1" if endpoint == "openai" else "https://api.anthropic.com/v1"
        )
    elif endpoint == "synthetic":
        url = "https://api.synthetic.new/openai/v1"
        if not model.startswith("hf:") or not model[3:].strip():
            raise ValueError(f"Use the full hf: model ID for {prefix}MODEL")
    elif endpoint == "gemini":
        url = "https://generativelanguage.googleapis.com/v1beta/openai"
    elif re.fullmatch(r"azure:[a-zA-Z0-9][a-zA-Z0-9-]{0,61}[a-zA-Z0-9]", endpoint):
        url = f"https://{endpoint.split(':')[1]}.openai.azure.com/openai/v1"
        api = "azure"
    elif re.fullmatch(r"bedrock:[a-z]{2}(?:-[a-z]+)+-[0-9]+", endpoint):
        url = f"https://bedrock-runtime.{endpoint.split(':')[1]}.amazonaws.com/openai/v1"
    else:
        raise ValueError(f"Choose a supported hosted preset for {prefix}URL")
    return Model(role=role, url=url, model=model, api=api)


def validate_http_endpoint(url):
    error = "Use an HTTP or HTTPS base URL without credentials, query or fragment."
    if not url.isprintable() or any(char in url for char in " \\?#"):
        raise ValueError(error)
    try:
        parsed = urlsplit(url)
        port = parsed.port
        httpx.URL(url)
    except (ValueError, httpx.InvalidURL):
        raise ValueError(error) from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or "@" in parsed.netloc
        or parsed.netloc.endswith(":")
        or port == 0
    ):
        raise ValueError(error)


def validate_url(url, secure, local):
    parsed = urlsplit(url)
    try:
        # urlsplit validates the port only when it is read.
        _ = parsed.port
    except ValueError:
        raise ValueError("Invalid endpoint port") from None
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise ValueError("Use a base URL without credentials, query or fragment")
    if parsed.scheme != secure and not (
        parsed.scheme == local and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("Only loopback may use an unencrypted connection")


class SpeechProfile(BaseModel):
    name: str
    key_role: str = ""
    url: str
    model: str = ""
    voice: str = ""
    key: SecretStr | None = None

    def identity(self):
        endpoint = urlsplit(self.url)
        provider = endpoint.hostname or self.url
        if endpoint.port is not None:
            provider = (
                f"[{provider}]:{endpoint.port}"
                if ":" in provider
                else f"{provider}:{endpoint.port}"
            )
        if endpoint.scheme == "wyoming":
            provider = f"wyoming://{provider}"
        return {
            "name": self.name,
            "provider": provider,
            "model": self.model,
            "voice": self.voice,
        }

    def environment(self, role):
        values = {"URL": self.url, "MODEL": self.model, "VOICE": self.voice}
        if self.key:
            values["KEY"] = self.key.get_secret_value()
        return {f"STUDIO_{role.upper()}_{k}": v for k, v in values.items() if v}


def speech_profiles(role, settings=None):
    get = os.getenv if settings is None else settings.get
    prefix = f"STUDIO_{role}_"
    profiles = {}
    names = ["default"] if get(prefix + "URL") else []
    if settings is None:
        names.extend(profile_names(prefix))
    for name in names:
        base = prefix if name == "default" else prefix + name.upper() + "_"
        url = get(base + "URL")
        if not url:
            raise ValueError(f"Set {base}URL")
        model = get(base + "MODEL", "")
        voice = get(base + "VOICE", "") if role == "TTS" else ""
        key = get(base + "KEY")
        source = get(base + "KEY_SOURCE", "environment")
        key_role = ""
        if source == "workspace":
            if key or not (
                url in {"deepgram", "elevenlabs"} or (url == "openai" and role == "STT")
            ):
                raise ValueError(
                    f"Workspace storage needs a hosted speech preset without {base}KEY"
                )
            key_role = f"{role.lower()}.{name}"
        elif source != "environment":
            raise ValueError(f"Use workspace or environment for {base}KEY_SOURCE")
        if url == "apple" and role == "TTS":
            model, key = "", None
        elif url == "apple":
            model = model or "en-US"
            if key or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){1,3}", model):
                raise ValueError(
                    f"Use an Apple locale such as en-US for {base}MODEL and omit {base}KEY"
                )
        elif url.startswith("wyoming://"):
            if (
                not re.fullmatch(r"wyoming://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?", url)
                or not urlsplit(url).port
            ):
                raise ValueError(f"Set {base}URL to a loopback Wyoming address with a port")
            if key or (role == "TTS" and model):
                raise ValueError(
                    f"Wyoming accepts only {base}URL and {base}{'VOICE' if role == 'TTS' else 'MODEL'}"
                )
        elif role == "STT" and url in {"openai", "elevenlabs"}:
            if not (key or key_role) or not model.strip():
                raise ValueError(f"Set {base}KEY and {base}MODEL for hosted recognition")
        elif url == "deepgram":
            if not (key or key_role) or not model or voice:
                raise ValueError(
                    f"Set {base}KEY and {base}MODEL. Deepgram selects the voice by model."
                )
        elif url == "elevenlabs" and role == "TTS":
            if not (key or key_role) or not model or not re.fullmatch(r"[A-Za-z0-9_-]+", voice):
                raise ValueError(f"Set {base}KEY, {base}MODEL and a voice ID in {base}VOICE")
        else:
            validate_http_endpoint(url)
            if not model or (role == "TTS" and not voice):
                raise ValueError(f"Check {base}MODEL and any required voice or key")
        profiles[name] = SpeechProfile(
            name=name, url=url, model=model, voice=voice, key=key, key_role=key_role
        )
    return profiles


def chat_adapter(model):
    return Adapter(lambda: Chat(model), json.dumps(model.identity()))


def voice_profiles(saved=None):
    return {
        role: {"default": saved[role]} if saved and role in saved else speech_profiles(role.upper())
        for role in ("tts", "stt")
    }


def adapters(saved=None):
    registry = {
        "demo": Adapter(
            Demo,
            "1",
            tools_visible=True,
            tool_policy="mock",
            mock_tools=("reschedule",),
            mock_factory=lambda mocks: Demo(mocks=mocks),
            decision_prefix=True,
        ),
        "demo-fixed": Adapter(
            lambda: Demo(True),
            "2",
            tools_visible=True,
            tool_policy="mock",
            mock_tools=("reschedule",),
            mock_factory=lambda mocks: Demo(True, mocks),
            decision_prefix=True,
        ),
    }
    if model := configured_model("TARGET"):
        registry["chat"] = chat_adapter(model)
    speech = {}
    if url := os.getenv("STUDIO_PIPECAT_URL"):
        from .voice_worker import VoiceProcess

        validate_url(url, "wss", "ws")
        capture = os.getenv("STUDIO_PIPECAT_RESULTS", "0")
        if capture not in {"0", "1"}:
            raise ValueError("Set STUDIO_PIPECAT_RESULTS to 0 or 1")
        results = capture == "1"
        registry["pipecat"] = Adapter(
            lambda: VoiceProcess(url, results=results), version("pipecat-ai")
        )
        profiles = voice_profiles(saved)
        if tts := profiles["tts"]:
            speech["pipecat-audio"] = {"tts": tts}
            registry["pipecat-audio"] = Adapter(
                lambda: VoiceProcess(url, True, results=results),
                version("pipecat-ai"),
                mode="audio",
            )
            if stt := profiles["stt"]:
                speech["pipecat-speech"] = {"tts": tts, "stt": stt}
                registry["pipecat-speech"] = Adapter(
                    lambda: VoiceProcess(url, True, True, results=results),
                    version("pipecat-ai"),
                    mode="audio",
                )
    if socket_url := os.getenv("STUDIO_WEBSOCKET_URL"):
        validate_url(socket_url, "wss", "ws")
        rate = os.getenv("STUDIO_WEBSOCKET_RATE", "16000")
        greeting = os.getenv("STUDIO_WEBSOCKET_GREETING", "0")
        key = os.getenv("STUDIO_WEBSOCKET_KEY", "")
        if rate not in {"8000", "16000", "24000", "48000"}:
            raise ValueError("STUDIO_WEBSOCKET_RATE must be 8000, 16000, 24000 or 48000")
        if greeting not in {"0", "1"}:
            raise ValueError("Set STUDIO_WEBSOCKET_GREETING to 0 or 1")
        if key and (not key.isascii() or not key.isprintable() or " " in key or len(key) > 4096):
            raise ValueError("Invalid WebSocket key")
        add_pcm(
            registry, speech, "websocket", socket_url, int(rate), greeting == "1", key, saved=saved
        )
    if room_url := os.getenv("STUDIO_LIVEKIT_URL"):
        from .carrier import configured
        from .sip import claims, configured_hangup

        validate_url(room_url, "wss", "ws")
        if not re.fullmatch(r"wss?://[^/@\\?#\s]+/?", room_url):
            raise ValueError("Use a LiveKit server URL without path or credentials")
        agent = os.getenv("STUDIO_LIVEKIT_AGENT", "")
        token = os.getenv("STUDIO_LIVEKIT_TOKEN", "")
        greeting = os.getenv("STUDIO_LIVEKIT_GREETING", "0")
        sip_call = os.getenv("STUDIO_LIVEKIT_SIP_CALL_ID")
        if sip_call is not None and not re.fullmatch(r"[!-~]{1,256}", sip_call):
            raise ValueError("Check STUDIO_LIVEKIT_SIP_CALL_ID")
        if not re.fullmatch(r"[!-~]{1,256}", agent) or greeting not in {"0", "1"}:
            raise ValueError("Check the LiveKit participant identity and greeting setting")
        participant = claims(token)
        caller = participant.get("sub")
        if not isinstance(caller, str) or not caller.strip() or caller == agent:
            raise ValueError(
                "Set STUDIO_LIVEKIT_TOKEN to a caller token with a distinct participant identity"
            )
        try:
            version("livekit")
        except PackageNotFoundError:
            raise ValueError("Install the livekit and voice extras for LiveKit audio") from None
        add_pcm(
            registry,
            speech,
            "livekit-sip" if sip_call else "livekit",
            room_url,
            16000,
            greeting == "1",
            token,
            {"type": "livekit", "agent": agent, "sip_call": sip_call},
            carrier=configured(sip_call),
            sip_hangup=configured_hangup(room_url, participant, sip_call),
            saved=saved,
        )
    if filename := os.getenv("STUDIO_DEEPGRAM_AGENT_SETTINGS"):
        from . import deepgram

        key = os.getenv("STUDIO_DEEPGRAM_AGENT_KEY", "")
        config, rate, greeting = deepgram.settings(filename, key)
        add_pcm(
            registry,
            speech,
            "deepgram",
            deepgram.ENDPOINT,
            rate,
            greeting,
            key,
            config,
            saved=saved,
        )
    if filename := os.getenv("STUDIO_OPENAI_REALTIME_SETTINGS"):
        from . import realtime

        key = os.getenv("STUDIO_OPENAI_REALTIME_KEY", "")
        endpoint, config = realtime.settings(filename, key)
        add_pcm(
            registry,
            speech,
            "openai-realtime",
            endpoint,
            realtime.RATE,
            False,
            key,
            config,
            saved=saved,
        )
    if agent := os.getenv("STUDIO_ELEVENLABS_AGENT_ID"):
        greeting = os.getenv("STUDIO_ELEVENLABS_AGENT_GREETING", "1")
        key = os.getenv("STUDIO_ELEVENLABS_AGENT_KEY", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", agent) or greeting not in {"0", "1"}:
            raise ValueError("Check the ElevenLabs agent ID and greeting setting")
        if key and not re.fullmatch(r"[!-~]{1,4096}", key):
            raise ValueError("Invalid ElevenLabs agent key")
        add_pcm(
            registry,
            speech,
            "elevenlabs",
            None,
            16000,
            greeting == "1",
            key,
            elevenlabs_agent=agent,
            saved=saved,
        )
    registry.update(hosted())
    add_voice(registry, speech, profile_names("STUDIO_VAPI_VOICE_"), saved)
    for name in filter(None, os.getenv("STUDIO_PLUGINS", "").split(",")):
        matches = list(entry_points(group="agent_studio.targets", name=name))
        if len(matches) != 1 or name in registry:
            raise ValueError(f"Duplicate or unavailable plugin {name}")
        release = check_plugin(matches[0], name, "target")
        try:
            adapter = matches[0].load()()
        except Exception:  # noqa: BLE001 - exclude secrets from plugin error messages
            raise ValueError(f"Cannot load target plugin {name}") from None
        if (
            not isinstance(adapter, Adapter)
            or type(adapter.api) is not int
            or adapter.api != SDK_VERSION
            or (release is not None and adapter.version != release)
            or not callable(adapter.factory)
        ):
            raise ValueError(f"Incompatible plugin {name}")
        registry[name] = adapter
    return registry, speech


def add_pcm(
    registry,
    speech,
    name,
    url,
    rate,
    greeting,
    key,
    settings=None,
    *,
    elevenlabs_agent=None,
    carrier=None,
    sip_hangup=None,
    saved=None,
    profiles=None,
):
    from .voice_worker import PcmCall

    if profiles is None:
        profiles = voice_profiles(saved)
        if not all(profiles.values()):
            raise ValueError(f"Configure both STUDIO_TTS and STUDIO_STT for {name} audio")
        try:
            version("pipecat-ai")
        except PackageNotFoundError:
            raise ValueError("Install the voice extra for WebSocket audio") from None
    speech[name] = profiles
    opening = "agent" if greeting else "caller"
    registry[name] = Adapter(
        lambda: PcmCall(
            url,
            rate,
            greeting,
            key,
            settings,
            elevenlabs_agent=elevenlabs_agent,
            carrier=carrier,
            sip_hangup=sip_hangup,
        ),
        f"PCM16 · {rate} Hz · "
        + (f"{opening} first" if greeting is not None else "agent settings")
        + (f" · {carrier.name} check" if carrier else "")
        + (" · SIP hangup on cancel" if sip_hangup else ""),
        mode="telephony" if name == "livekit-sip" else "audio",
        acoustic_fixtures=name == "websocket"
        and urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"},
    )


def add_account_audio(registry, speech, labels, account, catalog, saved):
    from . import realtime
    from .schema import digest

    profiles = voice_profiles(saved)
    if not all(profiles.values()):
        return
    version("pipecat-ai")
    key = account.key.get_secret_value()
    for entry in catalog:
        if account.provider == "elevenlabs":
            target = f"{account.label}.{digest([entry.id])[:24]}"
            add_pcm(
                registry,
                speech,
                target,
                None,
                16000,
                None,
                key,
                elevenlabs_agent=entry.id,
                profiles=profiles,
            )
            label, kind = entry.name, "agent"
        else:
            target = f"{account.label}.{entry.id}"
            url, config = realtime.configuration(
                account.model, account.output_voice, account.instructions.get_secret_value()
            )
            add_pcm(
                registry, speech, target, url, realtime.RATE, False, key, config, profiles=profiles
            )
            label, kind = f"{account.model} · {account.output_voice}", "model"
        labels[target] = {"label": label, "kind": kind, "account": account.label}


def voice_requirements(saved):
    actions = []
    try:
        profiles = voice_profiles(saved)
        missing = [
            title
            for role, title in (("tts", "Caller voice"), ("stt", "Reply transcription"))
            if not profiles[role]
        ]
        if missing:
            actions.append(f"Configure {' and '.join(missing)} under Integrations → Speech.")
    except ValueError:
        actions.append("Check the server speech settings.")
    try:
        version("pipecat-ai")
    except PackageNotFoundError:
        actions.append("Install the voice extra and restart Studio.")
    return " ".join(actions)


def add_retell_voice(registry, speech, labels, account, catalog, saved):
    from .retell import RetellCall
    from .schema import digest

    profiles = voice_profiles(saved)
    if not all(profiles.values()):
        return
    version("pipecat-ai")
    rtc_version = version("aiortc")
    for entry in catalog:
        if entry.kind != "voice_agent":
            continue
        target = f"retell-voice.{account.name}.{digest([entry.id])[:24]}"
        speech[target] = profiles
        registry[target] = Adapter(
            lambda agent=entry.id: RetellCall(agent, account.key),
            f"Retell WebRTC · aiortc {rtc_version}",
            mode="audio",
        )
        labels[target] = {"label": entry.name, "kind": "agent", "account": account.label}


def add_voice(registry, speech, names, saved=None):
    if names:
        from .voice_worker import VapiCall

        profiles = voice_profiles(saved)
        if not all(profiles.values()):
            raise ValueError("Configure both STUDIO_TTS and STUDIO_STT for Vapi voice calls")
        voice_version = version("pipecat-ai")
        for profile in names:
            if not any(f"{name}.{profile}" in registry for name in ("vapi", "vapi-squad")):
                raise ValueError(f"Add {profile} to STUDIO_VAPI_PROFILES before enabling voice")
            for name in ("vapi", "vapi-squad"):
                if chat := registry.get(f"{name}.{profile}"):
                    target = f"{name}-voice.{profile}"
                    speech[target] = profiles
                    registry[target] = Adapter(
                        lambda factory=chat.factory: VapiCall(factory),
                        voice_version,
                        mode="audio",
                    )
