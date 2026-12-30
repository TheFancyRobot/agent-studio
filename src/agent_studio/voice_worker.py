"""One Pipecat session per subprocess.

Pipecat's WorkerRunner installs SIGINT handlers on its event loop. Isolate
these handlers so Ctrl+C always remains under the web server's control.
"""

import asyncio
import json
import math
import os
import re
import sys
from urllib.parse import urlsplit

import httpx

from .adapters import Pipecat, PipecatResult
from .providers import VAPI_RATE, HostedTargetError, SpeechRequestError
from .sdk import Event
from .startup import studio_port


class VoiceProcess:
    def __init__(self, url, audio=False, listen=False, *, results=False):
        self.results = results
        self.listen = listen
        self.url = url
        self.audio = audio
        self.process = None
        self.speech_env = {}
        self.record_fd = None
        self.live = False
        self.partial = ""
        self.window = self.receipt = None

    async def read(self):
        line = await self.process.stdout.readline()
        if not line:
            raise ConnectionError("Voice process stopped")
        return json.loads(line)

    async def write(self, item):
        self.process.stdin.write(json.dumps(item).encode() + b"\n")
        await self.process.stdin.drain()

    async def start(self):
        env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "HOME", "LANG", "TMPDIR", "SYSTEMROOT"}
        }
        env.update(self.speech_env)
        self.process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-m",
            "agent_studio.voice_worker",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            # Audio diagnostics can contain private routes, signed URLs and session instructions.
            stderr=asyncio.subprocess.DEVNULL if self.audio else None,
            limit=1024 * 1024,
            env=env,
            pass_fds=(self.record_fd,) if self.record_fd is not None else (),
        )
        await self.write(
            {
                "url": self.url,
                "pcm_rate": getattr(self, "rate", None),
                "acoustics": getattr(self, "acoustics", None),
                "socket_key": getattr(self, "socket_key", ""),
                "socket_settings": getattr(self, "socket_settings", None),
                "elevenlabs": bool(getattr(self, "elevenlabs_agent", None)),
                "expect_greeting": getattr(self, "expect_greeting", False),
                "audio": self.audio,
                "results": self.results,
                "listen": self.listen,
                "live": self.live,
                "record_path": f"/dev/fd/{self.record_fd}" if self.record_fd is not None else None,
            }
        )
        ready = await self.read()
        if isinstance(ready, dict) and "sip_sid" in ready:
            self.sip_sid = ready["sip_sid"]
            ready = await self.read()
        if isinstance(ready, dict) and "greeting" in ready:
            self.greeting = ready["greeting"]
            self.greeting_unavailable = self.greeting is None
        elif ready != "ready":
            raise ConnectionError("Voice process startup failed")

    async def turn(self, text):
        await self.write(text)
        try:
            while (item := await self.read()) is not None:
                if item.get("error") == "tts":
                    raise HostedTargetError(
                        "Caller synthesis failed. Check the caller voice service."
                    )
                if item.get("error") == "stt":
                    raise HostedTargetError(
                        "Reply transcription failed. Check the recognition service."
                    )
                if item.get("error") == "timeout":
                    raise TimeoutError("Voice turn timed out")
                if "error" in item:
                    raise ConnectionError("Voice process failed during a turn")
                if "partial" in item:
                    self.partial = item["partial"]
                    continue
                if "window" in item:
                    self.set_window(item["window"])
                    continue
                model = PipecatResult if "turns_back" in item else Event
                event = model.model_validate(item)
                if event.kind == "recognition":
                    self.partial = ""
                if event.kind == "interruption" and event.data.get("status") in ("sent", "missed"):
                    self.partial = ""
                    if self.live and (
                        event.data["status"] == "sent" or "duration_ms" in event.data
                    ):
                        self.set_window(None, sent=True)
                yield event
        finally:
            self.partial = ""
            self.set_window(None)

    def set_window(self, window, *, sent=False):
        self.window = window
        if self.receipt and not self.receipt.done():
            self.receipt.set_result(sent)
        self.receipt = None

    async def interrupt(self, window, clip):
        if not window or window != self.window or self.receipt is not None:
            return False
        self.receipt = receipt = asyncio.get_running_loop().create_future()
        try:
            delivery = clip["duration_ms"] / 1000 if isinstance(self, PcmCall) else 0
            async with asyncio.timeout(10 + delivery):
                await self.write({"window": window, **clip})
                return await receipt
        except (TimeoutError, ConnectionError):
            raise ValueError(
                "Could not confirm delivery. Check the transcript before retrying."
            ) from None

    async def close(self):
        self.set_window(None)
        if not self.process or self.process.returncode is not None:
            return
        self.process.stdin.close()
        try:
            await asyncio.wait_for(self.process.wait(), 8 if self.record_fd is not None else 3)
        finally:
            if self.process.returncode is None:
                self.process.kill()
                await self.process.wait()


class PcmCall(VoiceProcess):
    def __init__(
        self,
        url,
        rate,
        expect_greeting=False,
        key="",
        settings=None,
        *,
        elevenlabs_agent=None,
        carrier=None,
        sip_hangup=None,
    ):
        super().__init__(url, audio=True, listen=True)
        self.rate = rate
        self.elevenlabs_agent = elevenlabs_agent
        self.carrier = carrier
        self.sip_hangup = sip_hangup
        self.sip_sid = None
        self.agent_key = key if elevenlabs_agent else ""
        self.socket_key = "" if elevenlabs_agent else key
        self.socket_settings = settings
        self.expect_greeting = expect_greeting
        self.greeting = None
        self.greeting_unavailable = False

    async def start(self):
        if self.carrier:
            await self.carrier.verify()
            self.socket_settings = {
                **self.socket_settings,
                "carrier_attributes": self.carrier.attributes,
                "twilio_elastic": bool(self.carrier.elastic_trunk),
            }
        if self.elevenlabs_agent:
            from .elevenlabs import address, agent_settings

            version_id = None
            if self.expect_greeting is None:
                self.expect_greeting, version_id = await agent_settings(
                    self.elevenlabs_agent, self.agent_key
                )
            self.url = await address(self.elevenlabs_agent, self.agent_key, version_id=version_id)
        await super().start()

    async def wait_input(self, queue):
        # A remote hangup must also end an idle interactive session.
        caller = asyncio.create_task(queue.get())
        disconnected = asyncio.create_task(self.read())
        try:
            await asyncio.wait((caller, disconnected), return_when=asyncio.FIRST_COMPLETED)
            if disconnected.done():
                if disconnected.result() == {"ended": True}:
                    return None
                raise HostedTargetError("Voice socket disconnected while waiting for input.")
            return caller.result()
        finally:
            caller.cancel()
            disconnected.cancel()
            await asyncio.gather(caller, disconnected, return_exceptions=True)


class CallTransportError(HostedTargetError):
    """The call identity is verified, but the audio endpoint cannot be used."""

    def __init__(self, call_id, reason, provider="Vapi"):
        self.call_id = call_id
        super().__init__(
            f"{provider} created the call, but Studio could not start audio. {reason} "
            "Use Refresh call details before retrying."
        )


class HostedCall(PcmCall):
    provider: str
    call_id: str | None = None
    observed_deployment: str | None = None
    hangup_warning = None

    def deployment_check(self, reported):
        observed = self.observed_deployment
        if observed is None:
            return None
        scope, _, version = (reported or "").rpartition("-v")
        if scope == observed.rpartition("-v")[0] and (
            reported == "retell-v0" or re.fullmatch(r"[1-9][0-9]*", version)
        ):
            return {"observed": observed, "matches": reported == observed}
        return {"observed": observed}

    async def check_speech(self):
        self.url = None
        # A local speech bridge may have stopped since the profile was saved.
        # Check reachability before creating a billable call. Live callers can use a mic.
        for role, label in (("STT", "Reply transcription"), ("TTS", "Caller voice")):
            url = self.speech_env.get(f"STUDIO_{role}_URL", "")
            if not url.startswith("wyoming://"):
                continue
            if urlsplit(url).port == studio_port():
                raise HostedTargetError(
                    f"{label} points to Studio. Choose a different Wyoming port in Settings. "
                    f"No {self.provider} call was requested."
                )
            if self.live and role == "TTS":
                continue
            from .wyoming import exchange, recognizer_available

            if role == "STT":
                if not await recognizer_available(url):
                    raise HostedTargetError(
                        "Reply transcription requires a local Wyoming speech recognizer. "
                        f"Start it or change the speech profile. No {self.provider} call was requested."
                    )
                continue

            try:
                async with asyncio.timeout(3), exchange(url):
                    pass
            except OSError:
                raise HostedTargetError(
                    f"{label} could not reach the local Wyoming service. "
                    f"Start the service or change the speech profile. No {self.provider} call was requested."
                ) from None

    async def start(self):
        try:
            await super().start()
        except ConnectionError:
            raise HostedTargetError(
                f"{self.provider} created the call, but the audio connection failed during startup. "
                "Use Refresh call details before retrying."
            ) from None


class VapiCall(HostedCall):
    provider = "Vapi"

    def __init__(self, factory):
        super().__init__(None, VAPI_RATE, settings={"type": "vapi"})
        self.factory = factory

    async def expects_greeting(self, account):
        target = await account.verify(*account.lookup)
        if "squadId" in account.agent:
            members = target.get("members")
            if not isinstance(members, list) or not members or not isinstance(members[0], dict):
                raise HostedTargetError("Cannot identify the opening Vapi squad member.")
            first = members[0]
            assistant = first.get("assistant")
            if assistant is None:
                member = first.get("assistantId")
                if not isinstance(member, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", member):
                    raise HostedTargetError("Invalid opening Vapi squad member.")
                assistant = await account.verify(
                    f"/assistant/{member}", {"id": member, "orgId": target["orgId"]}
                )
            target = {
                **assistant,
                **(first.get("assistantOverrides") or {}),
                **(target.get("membersOverrides") or {}),
            }
        mode = target.get("firstMessageMode", "assistant-speaks-first")
        if mode == "assistant-speaks-first-with-model-generated-message":
            return True
        return mode != "assistant-waits-for-user" and bool(
            (target.get("firstMessage") or "").strip()
        )

    async def _call(self, call_id):
        if not isinstance(call_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", call_id):
            raise ValueError("Invalid saved Vapi call ID.")
        account = self.factory()
        try:
            async with asyncio.timeout(10):
                call = await account.verify(
                    f"/call/{call_id}",
                    {"id": call_id, "orgId": account.lookup[1]["orgId"], **account.agent},
                    limit=4 * 1024 * 1024,
                )
        except (HostedTargetError, TimeoutError):
            raise ValueError(
                "Cannot verify this call. Check the original Vapi account, target, read access and 4 MiB call record limit."
            ) from None
        finally:
            await account.close()

        return call

    async def outputs(self, call_id):
        artifact = (await self._call(call_id)).get("artifact")
        rows = artifact.get("structuredOutputs") if isinstance(artifact, dict) else None
        if not rows:
            raise ValueError(
                "No structured outputs yet. Check Vapi configuration and try again later."
            )
        invalid = "Invalid or oversized structured outputs. Inspect the call in Vapi."
        if not isinstance(rows, dict) or len(rows) > 100:
            raise ValueError(invalid)
        preview = {}
        for key, row in rows.items():
            if not isinstance(row, dict) or "result" not in row:
                raise ValueError(invalid)
            preview[key] = {"result": row["result"]}
            if isinstance(row.get("name"), str):
                preview[key]["name"] = row["name"]
        try:
            # Keep JSON as text so clients preserve large numbers and escaped control characters.
            if len(json.dumps(preview, allow_nan=False)) > 16384:
                raise ValueError
            text = json.dumps(preview, indent=2)
        except (ValueError, RecursionError):
            raise ValueError(invalid) from None
        if len(text) > 32768:
            raise ValueError(invalid)
        return {"json": text}

    async def details(self, call_id):
        call = await self._call(call_id)
        # Do not retain provider URLs, transcripts, private IDs or arbitrary metadata.
        result = {}
        for field, key in (("status", "status"), ("endedReason", "end_reason")):
            value = call.get(field)
            if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,180}", value):
                result[key] = value
        if "status" not in result:
            raise ValueError("Vapi did not return a valid call status.")
        cost = call.get("cost")
        if type(cost) in (int, float) and 0 <= cost < 1e12 and math.isfinite(cost):
            result["cost_usd"] = cost
        artifact = call.get("artifact")
        if isinstance(artifact, dict):
            activations = artifact.get("assistantActivations")
            if isinstance(activations, list) and 0 < len(activations) <= 100:
                labels = {}
                sequence = []
                for row in activations:
                    member = row.get("assistantId") if isinstance(row, dict) else None
                    if not isinstance(member, str) or not re.fullmatch(
                        r"[a-zA-Z0-9_-]{1,128}", member
                    ):
                        break
                    sequence.append(labels.setdefault(member, len(labels) + 1))
                else:
                    result["assistant_sequence"] = sequence
        return result

    async def create(self):
        self.observed_deployment = None
        await self.check_speech()
        account = self.factory()
        try:
            self.expect_greeting = await self.expects_greeting(account)
            transport = {
                "provider": "vapi.websocket",
                "audioFormat": {"format": "pcm_s16le", "container": "raw", "sampleRate": VAPI_RATE},
            }
            call = await account.post("/call", {**account.agent, "transport": transport})
        except httpx.HTTPStatusError as exc:
            raise HostedTargetError(
                f"Vapi returned HTTP {exc.response.status_code} during call creation. "
                "Check the Vapi API logs before retrying."
            ) from None
        except HostedTargetError:
            raise
        except (httpx.RequestError, ValueError, RecursionError):
            raise HostedTargetError(
                "Studio could not confirm whether Vapi created the call. "
                "Check Vapi call logs before retrying."
            ) from None
        finally:
            await account.close()
        if not isinstance(call, dict):
            raise HostedTargetError("Unexpected Vapi call response. Check the Vapi dashboard.")
        call_id = call.get("id")
        if (
            not isinstance(call_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", call_id)
            or call.get("orgId") != account.lookup[1]["orgId"]
            or any(call.get(k) != v for k, v in account.agent.items())
        ):
            raise HostedTargetError("Unexpected Vapi call identity. Check the Vapi dashboard.")
        channel = call.get("transport")
        if not isinstance(channel, dict):
            raise CallTransportError(call_id, "Vapi did not return WebSocket connection details.")
        if channel.get("provider") != transport["provider"]:
            raise CallTransportError(call_id, "The transport provider must be vapi.websocket.")
        if channel.get("audioFormat", transport["audioFormat"]) != transport["audioFormat"]:
            raise CallTransportError(call_id, "The audio format must be raw 24 kHz PCM16.")
        url = channel.get("websocketCallUrl")
        if not isinstance(url, str) or not url:
            raise CallTransportError(call_id, "The WebSocket address is missing or invalid.")
        path = f"/{call_id}/transport"
        if not url.endswith(path):
            raise CallTransportError(call_id, "The WebSocket path does not match this call.")
        if not re.fullmatch(
            r"wss://(?:api|phone-call-websocket\.(?:"
            r"aws-[a-z]{2}-[a-z]+-[0-9]+-backend-production[0-9]+"
            r"|vapi-prod-[0-9]+-backend-[0-9]+))\.vapi\.ai",
            url.removesuffix(path),
        ):
            raise CallTransportError(
                call_id, "Studio rejected an unsupported WebSocket host or protocol."
            )
        kind = "squad" if "squadId" in account.agent else "assistant"
        version = call.get(f"{kind}Version")
        # Keep the longest label (vapi-assistant-v plus digits) within 80 characters.
        if isinstance(version, str) and re.fullmatch(r"v[1-9][0-9]{0,63}", version):
            self.observed_deployment = f"vapi-{kind}-{version}"
        self.url = url
        return call_id


async def main():
    config = json.loads(await asyncio.to_thread(sys.stdin.readline))
    rate = config.pop("pcm_rate", None)
    acoustics = config.pop("acoustics", None)
    key = config.pop("socket_key", "")
    settings = config.pop("socket_settings", None)
    elevenlabs = config.pop("elevenlabs", False)
    expect_greeting = config.pop("expect_greeting", False)
    if rate:
        from .pcm import PcmSocket

        session = PcmSocket(
            config["url"],
            config["live"],
            config["record_path"],
            rate,
            expect_greeting,
            key,
            settings,
            eleven=elevenlabs,
            acoustics=acoustics,
        )
    else:
        session = Pipecat(**config)

    async def respond(text):
        try:
            async for event in session.turn(text):
                print(
                    json.dumps(event) if isinstance(event, dict) else event.model_dump_json(),
                    flush=True,
                )
            print("null", flush=True)
        except Exception as exc:
            # Unblock the parent without forwarding provider messages.
            error = "timeout" if isinstance(exc, TimeoutError) else True
            if isinstance(exc, SpeechRequestError):
                error = exc.role
            print(json.dumps({"error": error}), flush=True)
            raise

    def disconnected(reader):
        # Keep the final reply and turn terminator ahead of the idle notification.
        if current and not current.done():
            current.add_done_callback(lambda _: disconnected(reader))
            return
        ended = current is not None and not reader.cancelled() and reader.exception() is None
        print('{"ended":true}' if ended else '{"error":true}', flush=True)

    def sip_joined(sid):
        print(json.dumps({"sip_sid": sid}), flush=True)

    current = None
    try:
        if rate and session.livekit and session.livekit["sip_call"]:
            # Until ready, the parent only closes stdin. Leave even during a long greeting.
            loop = asyncio.get_running_loop()
            loop.add_reader(sys.stdin, asyncio.current_task().cancel)
            try:
                ready = await session.start(sip_joined)
            finally:
                loop.remove_reader(sys.stdin)
        else:
            ready = await session.start()
        if rate and session.live:
            session.reader.add_done_callback(disconnected)
        print(json.dumps(ready or "ready"), flush=True)
        async with asyncio.TaskGroup() as tasks:
            while line := await asyncio.to_thread(sys.stdin.readline):
                item = json.loads(line)
                if isinstance(item, dict) and "window" in item:
                    await session.interrupt(item)
                else:
                    if current:
                        await current
                    current = tasks.create_task(respond(item))
            if current:
                current.cancel()
    finally:
        await session.close()


if __name__ == "__main__":
    asyncio.run(main())
