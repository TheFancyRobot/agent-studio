"""One browser-opened workspace. Only its original Studio can launch siblings."""

import asyncio
import json
import os
import socket
import sys
from contextlib import ExitStack

import uvicorn

from . import checkouts, storage
from .api import create_app
from .definitions import read_checkout
from .schema import parse
from .workspace_sessions import UNAVAILABLE, Start, send


class Worker(uvicorn.Server):
    def __init__(self, reader, writer, listener, message):
        self.reader, self.writer = reader, writer
        self.lock = asyncio.Lock()
        self.advertisement = ExitStack()
        self.home = message.pop("home")
        request = Start.model_validate(message)
        self.port = listener.getsockname()[1]
        os.environ["STUDIO_PORT"] = str(self.port)
        root = checkouts.registered(request.id)
        parse(read_checkout(root))
        app = create_app(root, port=self.port, expected_id=request.id, browser=request, worker=self)
        # Leave time to finish jobs before the owner's hard shutdown deadline.
        super().__init__(
            uvicorn.Config(
                app,
                port=self.port,
                proxy_headers=False,
                access_log=False,
                timeout_graceful_shutdown=10,
            )
        )

    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            send(self.writer, {"port": self.port})

    def request_close(self):
        # Withdraw Switch synchronously while the worker still holds the history lock.
        self.advertisement.close()
        self.should_exit = True

    async def on_tick(self, counter):
        # The socket also closes if the owning Studio exits unexpectedly.
        if self.reader.at_eof() or self.reader.exception():
            self.request_close()
        return await super().on_tick(counter)

    async def open(self, message):
        # Finish consuming the matching reply even if the browser leaves mid-request.
        return await asyncio.shield(self._request(message))

    async def _request(self, message):
        async with self.lock:
            try:
                send(self.writer, message)
                return json.loads(await self.reader.readline())
            except (OSError, ValueError):
                self.request_close()
                return {"error": UNAVAILABLE}


async def main():
    reader, writer = await asyncio.open_connection(sock=socket.socket(fileno=int(sys.argv[1])))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        try:
            server = Worker(reader, writer, listener, json.loads(await reader.readline()))
        except storage.PassphraseRequired as step:
            send(writer, {"step": str(step)})
        except storage.WrongPassphrase:
            send(writer, {"error": "Incorrect passphrase or damaged workspace header."})
        except (ValueError, OSError):
            send(writer, {"error": UNAVAILABLE})
        else:
            await server.serve(sockets=[listener])
        finally:
            writer.close()
            await writer.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
