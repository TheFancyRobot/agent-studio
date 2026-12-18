"""Drive a real stdio client against the same server as the browser."""

import asyncio
import json
import os
import subprocess
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    exe = str(Path("../.venv/bin/agent-studio").resolve())
    params = StdioServerParameters(command=exe, args=["mcp"], env={"STUDIO_PORT": "18765"})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        result = await client.call_tool("run", {"selection": "reschedule", "change": "sdk-check"})
        assert not result.isError, result.content
        id = json.loads(result.content[0].text)["ids"][0]
        for _ in range(60):
            status = await client.call_tool("show", {"id": id})
            row = json.loads(status.content[0].text)
            if not row["busy"]:
                break
            await asyncio.sleep(0.1)
        assert row["verdict"] == "fail" and row["actor"] == "mcp"
        cli = subprocess.check_output([exe, "show", id], env={**os.environ, "STUDIO_PORT": "18765"})
        assert json.loads(cli) == row
        print(json.dumps(row))


asyncio.run(main())
