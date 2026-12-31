"""Start one loopback service per registered checkout and supervise it from Studio."""

import asyncio
import json
import os
import socket
import sys
from typing import Literal

from pydantic import Field, SecretStr, model_validator

from . import checkouts, storage
from .schema import Schema

UNAVAILABLE = "Could not open this workspace. Check the checkout, private history and key store."


class Selection(Schema):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")


class Start(Selection):
    action: Literal["open", "create", "unlock"] = "open"
    passphrase: SecretStr | None = Field(default=None, max_length=4096)


class Open(Start):
    confirmation: SecretStr | None = Field(default=None, max_length=4096)

    @model_validator(mode="after")
    def validate_action(self):
        if self.action == "create":
            if self.passphrase is None or len(self.passphrase.get_secret_value().strip()) < 12:
                raise ValueError("Use at least 12 characters.")
            if self.passphrase != self.confirmation:
                raise ValueError("Passphrases do not match.")
        elif (
            self.confirmation is not None
            or (self.action == "unlock" and not self.passphrase)
            or (self.action == "open" and self.passphrase is not None)
        ):
            raise ValueError("Check the workspace unlock fields.")
        return self

    def message(self):
        return {
            "id": self.id,
            "action": self.action,
            "passphrase": self.passphrase.get_secret_value() if self.passphrase else None,
        }


def send(writer, message):
    writer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")


def _existing(identifier, action):
    checkouts.registered(identifier)
    folder = checkouts._registry() / identifier
    if port := checkouts._port(folder):
        if action != "open":
            return {"error": "Workspace already opened. Cancel and refresh the list to switch."}
        return {"port": port}
    if action == "open":
        history = folder / ".agent-studio"
        if not history.exists() and (folder / "unopened").is_file():
            return {"step": "create"}
        header = history / storage.HEADER
        if (
            not history.is_symlink()
            and not header.is_symlink()
            and header.is_file()
            and header.stat().st_size == storage.WRAPPED_SIZE
            and not (history / storage.REMEMBERED).exists()
        ):
            return {"step": "unlock"}


async def _stop(process, writer):
    writer.close()
    try:
        await asyncio.wait_for(process.wait(), 15)
    except TimeoutError:
        process.kill()
        await process.wait()


class Sessions:
    """Only the original service owns workers. Closing one never closes its siblings."""

    def __init__(self, home):
        self.home = home
        self.lock = asyncio.Lock()
        self.workers = {}
        self.stopping = False

    async def stop(self):
        self.stopping = True
        async with self.lock:
            for writer in self.workers.values():
                writer.close()
        await asyncio.gather(*self.workers, return_exceptions=True)

    async def _relay(self, process, reader, writer):
        # A child can ask to open another checkout over its inherited private socket.
        try:
            while line := await reader.readline():
                send(writer, await self.open(json.loads(line)))
                del line
        except (OSError, ValueError):
            pass
        finally:
            await _stop(process, writer)

    async def open(self, message):
        async with self.lock:
            if self.stopping:
                return {"error": UNAVAILABLE}
            try:
                result = await asyncio.to_thread(_existing, message["id"], message["action"])
                if result:
                    return result
                return await self._start(message)
            except (OSError, ValueError, TimeoutError):
                return {"error": UNAVAILABLE}

    async def _start(self, message):
        # Do not inherit the launcher's provider settings, plugins, key file or Git remote.
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            in {
                "PATH",
                "HOME",
                "USER",
                "LOGNAME",
                "LANG",
                "LC_ALL",
                "TMPDIR",
                "SSH_AUTH_SOCK",
                "DBUS_SESSION_BUS_ADDRESS",
                "XDG_CONFIG_HOME",
                "XDG_RUNTIME_DIR",
                "XDG_DATA_HOME",
                "STUDIO_GATE_POLICY",
                "STUDIO_KEYCHAIN_PROMPT",
            }
        }
        parent, child = socket.socketpair()
        with child:
            reader, writer = await asyncio.open_connection(sock=parent)
            try:
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-I",
                    "-m",
                    "agent_studio.workspace_worker",
                    str(child.fileno()),
                    pass_fds=(child.fileno(),),
                    cwd=checkouts._registry(),
                    env=env,
                    start_new_session=True,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
            except BaseException:
                writer.close()
                raise
        try:
            send(writer, {"home": self.home, **message})
            reply = json.loads(await asyncio.wait_for(reader.readline(), timeout=45))
            if "port" in reply:
                task = asyncio.create_task(self._relay(process, reader, writer))
                self.workers[task] = writer
                task.add_done_callback(self.workers.pop)
                writer = None
            return reply
        finally:
            if writer is not None:
                await _stop(process, writer)
