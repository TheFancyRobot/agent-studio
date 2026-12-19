"""One Pipecat session per subprocess.

Pipecat's WorkerRunner installs SIGINT handlers on its event loop. Isolate
these handlers so Ctrl+C always remains under the web server's control.
"""

import asyncio
import json
import os
import re
import sys

from .adapters import Pipecat
from .providers import VAPI_RATE, HostedTargetError
from .sdk import Event


class VoiceProcess:
    def __init__(self, url, audio=False, listen=False):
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
            limit=1024 * 1024,
            env=env,
            pass_fds=(self.record_fd,) if self.record_fd is not None else (),
        )
        await self.write(
            {
                "url": self.url,
                "vapi": isinstance(self, VapiCall),
                "audio": self.audio,
                "listen": self.listen,
                "live": self.live,
                "record_path": f"/dev/fd/{self.record_fd}" if self.record_fd is not None else None,
            }
        )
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
                if "error" in item:
                    raise ConnectionError("Voice process failed during a turn")
                if "partial" in item:
                    self.partial = item["partial"]
                    continue
                if "window" in item:
                    self.set_window(item["window"])
                    continue
                event = Event.model_validate(item)
                if event.kind == "recognition":
                    self.partial = ""
                if event.kind == "interruption" and event.data.get("status") in ("sent", "missed"):
                    self.partial = ""
                    if self.live and event.data["status"] == "sent":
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
            async with asyncio.timeout(10):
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


class VapiCall(VoiceProcess):
    def __init__(self, factory):
        super().__init__(None, audio=True, listen=True)
        self.factory = factory
        self.greeting = None
        self.greeting_unavailable = False

    async def wait_input(self, queue):
        # A remote hangup must also end an idle interactive session.
        caller = asyncio.create_task(queue.get())
        disconnected = asyncio.create_task(self.read())
        try:
            await asyncio.wait((caller, disconnected), return_when=asyncio.FIRST_COMPLETED)
            if disconnected.done():
                raise HostedTargetError("Vapi disconnected. Check the call in the Vapi dashboard.")
            return caller.result()
        finally:
            caller.cancel()
            disconnected.cancel()
            await asyncio.gather(caller, disconnected, return_exceptions=True)

    async def create(self):
        account = self.factory()
        try:
            await account.start()
            transport = {
                "provider": "vapi.websocket",
                "audioFormat": {"format": "pcm_s16le", "container": "raw", "sampleRate": VAPI_RATE},
            }
            call = await account.post("/call", {**account.agent, "transport": transport})
        finally:
            await account.close()
        call_id = call.get("id")
        if (
            not isinstance(call_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", call_id)
            or call.get("orgId") != account.lookup[1]["orgId"]
            or any(call.get(k) != v for k, v in account.agent.items())
        ):
            raise HostedTargetError("Unexpected Vapi call identity. Check the Vapi dashboard.")
        channel = call.get("transport") or {}
        url = channel.get("websocketCallUrl") if isinstance(channel, dict) else None
        if (
            not isinstance(url, str)
            or channel.get("provider") != "vapi.websocket"
            or channel.get("audioFormat", transport["audioFormat"]) != transport["audioFormat"]
            or not re.fullmatch(
                r"wss://(?:api|phone-call-websocket\.aws-[a-z]{2}-[a-z]+-[0-9]+-backend-production[0-9]+)"
                rf"\.vapi\.ai/{call_id}/transport",
                url,
            )
        ):
            raise HostedTargetError("Unexpected Vapi transport. Check the Vapi dashboard.")
        self.url = url
        return call_id


async def main():
    config = json.loads(await asyncio.to_thread(sys.stdin.readline))
    vapi = config.pop("vapi", False)
    if vapi:
        from .vapi import VapiSocket

        session = VapiSocket(config["url"], config["live"], config["record_path"])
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
        except Exception:
            # Unblock the parent even if the command reader is waiting on stdin.
            print('{"error":true}', flush=True)
            raise

    try:
        ready = await session.start()
        if vapi and session.live:
            session.reader.add_done_callback(lambda _: print('{"error":true}', flush=True))
        print(json.dumps(ready or "ready"), flush=True)
        async with asyncio.TaskGroup() as tasks:
            current = None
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
