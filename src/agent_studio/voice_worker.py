"""One Pipecat session per subprocess.

Pipecat's WorkerRunner installs SIGINT handlers on its event loop. Isolate
these handlers so Ctrl+C always remains under the web server's control.
"""

import asyncio
import json
import os
import sys

from .adapters import Pipecat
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
                "audio": self.audio,
                "listen": self.listen,
                "live": self.live,
                "record_path": f"/dev/fd/{self.record_fd}" if self.record_fd is not None else None,
            }
        )
        if await self.read() != "ready":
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


async def main():
    config = json.loads(await asyncio.to_thread(sys.stdin.readline))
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
        await session.start()
        print('"ready"', flush=True)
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
