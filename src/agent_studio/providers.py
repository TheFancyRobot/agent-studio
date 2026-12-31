"""Operator-selected provider sessions. No credentials in event payloads."""

import asyncio
import base64
import json
import os
import re
import tempfile
import time
import wave
from contextlib import asynccontextmanager
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Literal
from urllib.parse import quote

import httpx
from pydantic import Field, SecretStr, model_validator

from . import realtime
from .schema import Schema, digest, unique_fields
from .sdk import Adapter, Event

# GPT-Live requires an explicit 24 kHz PCM transport.
VAPI_RATE = 24000


class HostedTargetError(ValueError):
    """A target verification failure safe to show in run history."""


async def bounded_json(response, limit):
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise ValueError
    data = bytearray()
    async for chunk in response.aiter_bytes():
        if len(data) + len(chunk) > limit:
            raise ValueError
        data.extend(chunk)
    return json.loads(data, object_pairs_hook=unique_fields)


class Hosted:
    def __init__(self, provider, field, agent, key, transport=None, *, lookup=None):
        self.provider = provider
        self.agent = {field: agent}
        self.lookup = lookup
        self.session = None
        self.chat_pending = False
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
        return response.json(object_pairs_hook=unique_fields)

    async def verify(self, path, expected, *, limit=None):
        try:
            if limit is None:
                response = await self.client.get(path)
                response.raise_for_status()
                target = response.json(object_pairs_hook=unique_fields)
            else:
                async with self.client.stream(
                    "GET", path, headers={"Accept-Encoding": "identity"}
                ) as response:
                    if response.status_code != 200:
                        raise ValueError
                    target = await bounded_json(response, limit)
        except (httpx.HTTPError, ValueError, RecursionError):
            raise HostedTargetError(
                "Cannot verify hosted target. Check the profile key, read access and ID."
            ) from None
        if not isinstance(target, dict) or any(target.get(k) != v for k, v in expected.items()):
            raise HostedTargetError("Hosted target or organization does not match the profile.")
        return target

    async def start(self):
        if self.lookup:
            await self.verify(*self.lookup)
        if self.provider == "retellai":
            # A cancelled request may have created a chat without returning its ID.
            self.chat_pending = True
            chat = (await self.post("/create-chat", self.agent))["chat_id"]
            if not isinstance(chat, str) or not chat.strip() or chat in {".", ".."}:
                raise HostedTargetError("Retell did not return a usable chat ID.")
            self.session = chat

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
            if self.provider == "retellai" and message.get("role") == "tool_call_invocation":
                # Retell sends an empty string for some built-in tools with no arguments.
                args = message["arguments"]
                data = {} if args == "" else json.loads(args, object_pairs_hook=unique_fields)
                yield Event(kind="tool", name=message["name"], data=data)
                continue
            for call in message.get("tool_calls") or []:
                fn = call["function"]
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    args = json.loads(args, object_pairs_hook=unique_fields)
                yield Event(kind="tool", name=fn["name"], data=args)
            if message.get("role") in {"assistant", "agent"} and message.get("content"):
                yield Event(kind="agent", text=message["content"])

    async def close(self):
        try:
            if self.provider == "retellai" and self.session:
                chat = quote(self.session, safe="")
                response = await self.client.patch("/end-chat/" + chat)
                if response.status_code == 400:
                    # Retell can reject End Chat when the agent already ended the chat.
                    await self.verify(
                        "/get-chat/" + chat,
                        {**self.agent, "chat_id": self.session, "chat_status": "ended"},
                        limit=4 * 1024 * 1024,
                    )
                elif response.status_code not in (200, 204):
                    response.raise_for_status()
                    # A 202 only acknowledges the request. Do not start another paid attempt.
                    raise HostedTargetError("Retell did not confirm the End Chat request.")
                self.chat_pending = False
        finally:
            await self.client.aclose()


KEY_ROLE = r"^(judge|caller|target|(tts|stt)\.[a-z][a-z0-9_]{0,31})$"


def profile_names(prefix):
    names = []
    for entry in os.getenv(prefix + "PROFILES", "").split(","):
        name = entry.strip()
        if not name:
            continue
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name) or name == "default" or name in names:
            raise ValueError(f"Invalid or duplicate name in {prefix}PROFILES")
        names.append(name)
    return names


SPECS = {
    "VAPI": [("vapi", "ASSISTANT", "assistantId"), ("vapi-squad", "SQUAD", "squadId")],
    "RETELL": [("retell", "AGENT", "agent_id")],
}
HOSTED_ID = r"[A-Za-z0-9_-]{1,128}"
CATALOG_PAGE_SIZE = 100
CATALOG_MAX_PAGES = 25


class CatalogEntry(Schema):
    kind: Literal["assistant", "squad", "agent", "voice_agent", "model"]
    id: str = Field(pattern=f"^{HOSTED_ID}$")
    name: str = Field(max_length=128)


async def _catalog_json(client, method, path, **kwargs):
    async with client.stream(
        method, path, headers={"Accept-Encoding": "identity"}, **kwargs
    ) as response:
        response.raise_for_status()
        return await bounded_json(response, 8 * 1024 * 1024)


async def _vapi_catalog(client, kind):
    windows = [{}]
    for _ in range(CATALOG_MAX_PAGES):
        if not windows:
            return
        limits = windows.pop()
        page = await _catalog_json(
            client, "GET", f"/{kind}", params={"limit": CATALOG_PAGE_SIZE, **limits}
        )
        if not isinstance(page, list) or len(page) > CATALOG_PAGE_SIZE:
            raise ValueError
        if len(page) < CATALOG_PAGE_SIZE:
            for row in page:
                yield row
            continue
        # The API documents timestamp filters without a page cursor or ordering guarantee.
        dates = sorted({datetime.fromisoformat(row["createdAt"]) for row in page})
        if any(date.tzinfo is None for date in dates):
            raise ValueError
        boundary = dates[len(dates) // 2].isoformat()
        if len(dates) == 1:
            tied = await _catalog_json(
                client,
                "GET",
                f"/{kind}",
                params={"limit": 1000, "createdAtGe": boundary, "createdAtLe": boundary},
            )
            if isinstance(tied, list) and len(tied) >= 1000:
                raise HostedTargetError(
                    "Vapi returned too many targets with the same creation time."
                )
            if not isinstance(tied, list) or len(tied) < len(page):
                raise ValueError
            for row in tied:
                yield row
            if limits.get("createdAtGt", limits.get("createdAtGe")) != boundary:
                windows.append({**limits, "createdAtLt": boundary})
            windows.append({**limits, "createdAtGt": boundary})
            continue
        windows.extend(({**limits, "createdAtLt": boundary}, {**limits, "createdAtGe": boundary}))
    if windows:
        raise HostedTargetError("The Vapi catalog exceeded the discovery limit.")


async def _retell_catalog(client, channel):
    params = {"limit": CATALOG_PAGE_SIZE}
    seen = set()
    for _ in range(CATALOG_MAX_PAGES):
        page = await _catalog_json(
            client,
            "POST",
            "/v2/list-agents",
            params=params,
            json={"filter_criteria": {"channel": {"type": "string", "op": "eq", "value": channel}}},
        )
        if not isinstance(page, dict) or type(page.get("has_more")) is not bool:
            raise ValueError
        items = page.get("items")
        if not isinstance(items, list) or len(items) > CATALOG_PAGE_SIZE:
            raise ValueError
        for row in items:
            if row["channel"] == channel and not row.get("is_suspended", False):
                yield row
        if not page["has_more"]:
            return
        key = page.get("pagination_key")
        if not isinstance(key, str) or not key or len(key) > 512 or key in seen:
            raise ValueError
        seen.add(key)
        params["pagination_key"] = key
    raise HostedTargetError("The Retell catalog exceeded the discovery limit.")


async def _elevenlabs_catalog(client):
    params = {"page_size": CATALOG_PAGE_SIZE, "archived": "false"}
    seen = set()
    for _ in range(CATALOG_MAX_PAGES):
        page = await _catalog_json(client, "GET", "/v1/convai/agents", params=params)
        if not isinstance(page, dict) or type(page.get("has_more")) is not bool:
            raise ValueError
        rows = page.get("agents")
        if not isinstance(rows, list) or len(rows) > CATALOG_PAGE_SIZE:
            raise ValueError
        for row in rows:
            if not isinstance(row, dict):
                raise TypeError
            if row.get("archived", False) is False:
                yield row
        if not page["has_more"]:
            return
        cursor = page.get("next_cursor")
        if not isinstance(cursor, str) or not cursor or len(cursor) > 2048 or cursor in seen:
            raise ValueError
        seen.add(cursor)
        params["cursor"] = cursor
    raise HostedTargetError("The ElevenLabs catalog exceeded the discovery limit.")


def hosted():
    entries = {}
    for provider, targets in SPECS.items():
        prefix = f"STUDIO_{provider}_"
        for profile in ["", *profile_names(prefix)]:
            base = prefix + (profile.upper() + "_" if profile else "")
            suffix = "." + profile if profile else ""
            configured = False
            for name, kind, field in targets:
                agent = os.getenv(base + kind + "_ID", "").strip()
                if agent:
                    entries[name + suffix] = hosted_adapter(
                        base,
                        profile,
                        field,
                        agent,
                        os.getenv(base + "KEY", "").strip(),
                        os.getenv(base + "ORG_ID"),
                    )
                    configured = True
            if profile and not configured:
                raise ValueError("Set " + " or ".join(base + k + "_ID" for _, k, _ in targets))
    return entries


def hosted_adapter(base, profile, field, agent, key, org):
    if not key:
        raise ValueError(f"Set {base}KEY")
    retell = field == "agent_id"
    if retell:
        org = None
    lookup = None
    if profile or org is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", agent):
            raise ValueError(f"Invalid target ID for {base}")
        if retell:
            lookup = (f"/get-chat-agent/{agent}", {"agent_id": agent})
        else:
            if not org or not org.strip():
                raise ValueError(f"Set {base}ORG_ID")
            resource = "assistant" if field == "assistantId" else "squad"
            lookup = (f"/{resource}/{agent}", {"id": agent, "orgId": org.strip()})
    provider = "retellai" if retell else "vapi"
    return Adapter(lambda: Hosted(provider, field, agent, key, lookup=lookup), "1")


class AccountRef(Schema):
    provider: Literal["vapi", "retell", "elevenlabs", "openai-realtime"]
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    revision: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")

    @property
    def label(self):
        return f"{self.provider}.{self.name}"


class RealtimeLookup(Schema):
    key: SecretStr = SecretStr("")
    account: AccountRef | None = None


class Account(AccountRef):
    key: SecretStr = SecretStr("")
    org_id: str = ""
    assistant_id: str = ""
    squad_id: str = ""
    agent_id: str = ""
    voice: bool = False
    model: str = Field(default="", max_length=128)
    output_voice: str = ""
    instructions: SecretStr = SecretStr("")

    @property
    def voice_only(self):
        return self.provider in {"openai-realtime", "elevenlabs"}

    @model_validator(mode="after")
    def validate_account(self):
        key = self.key.get_secret_value()
        if self.name == "default" or (
            not re.fullmatch(r"[!-~]{1,4096}", key) and (key or not self.revision)
        ):
            raise ValueError("Invalid account name or key")
        for value in (self.org_id, self.assistant_id, self.squad_id, self.agent_id):
            if value and not re.fullmatch(HOSTED_ID, value):
                raise ValueError("Invalid identifier")
        prompt = self.instructions.get_secret_value()
        if self.provider == "openai-realtime":
            if (
                not realtime.audio_model(self.model)
                or self.output_voice not in realtime.VOICES
                or (not prompt.strip() and (prompt or not self.revision))
                or len(prompt.encode("utf-8")) > realtime.INSTRUCTION_BYTES
            ):
                raise ValueError("Check the Realtime model, output voice and instructions.")
        elif self.model or self.output_voice or prompt:
            raise ValueError("Only OpenAI Realtime accepts session settings.")
        if self.voice_only:
            if self.org_id or self.assistant_id or self.squad_id or self.agent_id:
                raise ValueError("Voice profiles use discovery, not explicit IDs.")
            self.voice = True
        elif self.provider == "vapi":
            if self.agent_id or ((self.assistant_id or self.squad_id) and not self.org_id):
                raise ValueError("Explicit Vapi target IDs require an organization.")
        elif self.org_id or self.assistant_id or self.squad_id:
            raise ValueError("Expected a Retell account.")
        return self

    def targets(self):
        return {
            f"{name}.{self.name}": hosted_adapter(
                self.label,
                self.name,
                field,
                agent,
                self.key.get_secret_value(),
                self.org_id or None,
            )
            for name, kind, field in SPECS[self.provider.upper()]
            if (agent := getattr(self, kind.lower() + "_id"))
        }

    def named_targets(self, catalog):
        targets = {}
        for entry in catalog:
            if entry.kind == "voice_agent" and self.provider == "retell":
                continue
            for name, kind, field in SPECS[self.provider.upper()]:
                if kind.lower() == entry.kind:
                    break
            else:
                raise ValueError("Unexpected target in this account's catalog.")
            profile = f"{self.name}.{digest([self.org_id, entry.id])[:24]}"
            adapter = hosted_adapter(
                self.label,
                profile,
                field,
                entry.id,
                self.key.get_secret_value(),
                self.org_id or None,
            )
            meta = {"label": entry.name, "kind": entry.kind, "account": self.label}
            targets[f"{name}.{profile}"] = adapter, meta
            if entry.id == getattr(self, entry.kind + "_id"):
                targets[f"{name}.{self.name}"] = adapter, {**meta, "alias": True}
        return targets

    async def discover(self):
        key = self.key.get_secret_value()
        if self.provider == "openai-realtime":
            from .model_catalog import realtime_models

            listing = await realtime_models(self.key)
            if not any(row["id"] == self.model for row in listing["models"]):
                raise ValueError(
                    "This key cannot list the selected Realtime model. Check model access."
                )
            return self, [
                CatalogEntry(
                    kind="model",
                    id=digest([self.model, self.output_voice])[:24],
                    name=self.model,
                )
            ]
        host = {
            "vapi": "https://api.vapi.ai",
            "retell": "https://api.retellai.com",
            "elevenlabs": "https://api.elevenlabs.io",
        }[self.provider]
        headers = (
            {"xi-api-key": key}
            if self.provider == "elevenlabs"
            else {"Authorization": f"Bearer {key}"}
        )
        items = {}
        org = self.org_id
        try:
            async with (
                asyncio.timeout(30),
                httpx.AsyncClient(
                    base_url=host,
                    headers=headers,
                    trust_env=False,
                    follow_redirects=False,
                ) as client,
            ):
                kinds = ["assistant", "squad"]
                if self.provider == "retell":
                    kinds = ["agent", "voice_agent"] if self.voice else ["agent"]
                elif self.provider == "elevenlabs":
                    kinds = ["voice_agent"]
                for kind in kinds:
                    if self.provider == "elevenlabs":
                        rows = _elevenlabs_catalog(client)
                    elif self.provider == "retell":
                        rows = _retell_catalog(client, "voice" if kind == "voice_agent" else "chat")
                    else:
                        rows = _vapi_catalog(client, kind)
                    async for row in rows:
                        if self.provider == "retell":
                            id, label = row["agent_id"], row.get("agent_name")
                        elif self.provider == "elevenlabs":
                            id, label = row["agent_id"], row.get("name")
                        else:
                            id, label = row["id"], row.get("name")
                            actual = row["orgId"]
                            if not re.fullmatch(HOSTED_ID, actual) or (org and org != actual):
                                raise HostedTargetError(
                                    "Vapi organization does not match this account."
                                )
                            org = actual
                        label = " ".join(label.split())[:128] if isinstance(label, str) else ""
                        if not label or not label.isprintable() or key in label:
                            label = f"Unnamed {kind.removeprefix('voice_')} · {digest(id)[:8]}"
                        entry = CatalogEntry(kind=kind, id=id, name=label)
                        items[kind, id] = entry
        except HostedTargetError as exc:
            raise ValueError(str(exc)) from None
        except (TimeoutError, httpx.TimeoutException):
            raise ValueError(
                "The provider took too long to list its targets. Retry discovery."
            ) from None
        except (ValueError, httpx.HTTPError, KeyError, TypeError, RecursionError):
            raise ValueError(
                "Could not list provider targets. Check the key and account read access, then retry."
            ) from None
        catalog = sorted(
            items.values(), key=lambda entry: (entry.kind, entry.name.casefold(), entry.id)
        )
        return self.model_copy(update={"org_id": org}), catalog

    async def verify(self):
        try:
            async with asyncio.timeout(10):
                for adapter in self.targets().values():
                    session = adapter.factory()
                    try:
                        # A Retell session start would create a chat.
                        await session.verify(*session.lookup)
                    finally:
                        await session.close()
        except (HostedTargetError, TimeoutError) as exc:
            raise ValueError(
                "Cannot verify account. Check the key, read permissions and target IDs."
            ) from exc


MAX_CALLER_PCM = 60 * 16000 * 2


def _caller_wav(pcm):
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_CALLER_PCM:
        raise ValueError("Expected up to 60 seconds of mono PCM16")
    audio = BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "none"))
        wav.writeframes(pcm)
    audio.seek(0)
    return audio


class SpeechRequestError(ConnectionError):
    def __init__(self, role):
        super().__init__(role)
        self.role = role


@asynccontextmanager
async def _speech_client(role, transport):
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=45, transport=transport) as client:
            yield client
    except httpx.HTTPError:
        raise SpeechRequestError(role) from None


async def synthesize(text, transport=None):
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
        model = os.environ["STUDIO_TTS_MODEL"]
        async with _speech_client("tts", transport) as client:
            if base == "deepgram":
                stream = client.stream(
                    "POST",
                    "https://api.deepgram.com/v1/speak",
                    headers={
                        "Accept-Encoding": "identity",
                        "Authorization": f"Token {os.environ['STUDIO_TTS_KEY']}",
                    },
                    params={
                        "model": model,
                        "encoding": "linear16",
                        "container": "none",
                        "sample_rate": 16000,
                    },
                    json={"text": text},
                )
            elif base == "elevenlabs":
                voice = os.environ["STUDIO_TTS_VOICE"]
                stream = client.stream(
                    "POST",
                    f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                    headers={
                        "Accept-Encoding": "identity",
                        "xi-api-key": os.environ["STUDIO_TTS_KEY"],
                    },
                    params={"output_format": "pcm_16000"},
                    json={"text": text, "model_id": model},
                )
            else:
                key = os.getenv("STUDIO_TTS_KEY")
                res = await client.post(
                    base.rstrip("/") + "/audio/speech",
                    headers={"Authorization": f"Bearer {key}"} if key else {},
                    json={
                        "model": model,
                        "voice": os.environ["STUDIO_TTS_VOICE"],
                        "input": text,
                        "response_format": "wav",
                    },
                )
                res.raise_for_status()
                return BytesIO(res.content)
            async with stream as res:
                res.raise_for_status()
                if res.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ValueError("Unexpected caller audio encoding")
                pcm = bytearray()
                async for chunk in res.aiter_bytes():
                    if len(pcm) + len(chunk) > MAX_CALLER_PCM:
                        raise ValueError("Expected up to 60 seconds of mono PCM16")
                    pcm.extend(chunk)
                return _caller_wav(pcm)


async def speak(client, text, boundary):
    start = time.monotonic()
    if isinstance(text, dict):
        audio = _caller_wav(base64.b64decode(text["pcm"], validate=True))
    else:
        audio = await synthesize(text)
    prepared = round((time.monotonic() - start) * 1000)
    boundary()
    await client.play(audio)
    return prepared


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
    async with _speech_client("stt", transport) as client:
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
        files = {"file": ("turn.wav", audio, "audio/wav")}
        if base in {"elevenlabs", "openai"}:
            if not key:
                raise ValueError("Missing recognition key")
            if base == "elevenlabs":
                url = "https://api.elevenlabs.io/v1/speech-to-text"
                headers = {"xi-api-key": key}
                fields = {"model_id": model, "tag_audio_events": "false"}
            else:
                url = "https://api.openai.com/v1/audio/transcriptions"
                headers = {"Authorization": f"Bearer {key}"}
                fields = {"model": model}
            async with client.stream(
                "POST",
                url,
                headers={**headers, "Accept-Encoding": "identity"},
                data=fields,
                files=files,
            ) as result:
                result.raise_for_status()
                payload = await bounded_json(result, 1024 * 1024)
                text = payload.get("text") if isinstance(payload, dict) else None
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("Missing transcript")
                text.encode("utf-8")
                return text
        result = await client.post(
            base.rstrip("/") + "/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            data={"model": model},
            files=files,
        )
        result.raise_for_status()
        return result.json()["text"]


def recognition_service(packets=None):
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.services.settings import STTSettings
    from pipecat.services.stt_service import SegmentedSTTService
    from pipecat.utils.time import time_now_iso8601

    class Recognition(SegmentedSTTService):
        async def run_stt(self, audio):
            start = time.monotonic()
            text = await transcribe(audio)
            if text.strip():
                result = {"recognition_ms": round((time.monotonic() - start) * 1000)}
                if packets:
                    result.update(packets.timing(audio, start))
                yield TranscriptionFrame(text, "agent", time_now_iso8601(), result=result)

    model = os.getenv("STUDIO_STT_MODEL")
    settings = (
        STTSettings(model=None, language=model)
        if os.getenv("STUDIO_STT_URL") == "apple"
        else STTSettings(model=model, language=None)
    )
    return Recognition(settings=settings)
