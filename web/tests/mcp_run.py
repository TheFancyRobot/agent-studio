"""Drive a real stdio client against the same server as the browser."""

import asyncio
import json
import os
import subprocess
from pathlib import Path

from mcp import Client, StdioServerParameters


async def main():
    exe = str(Path("../.venv/bin/agent-studio").resolve())
    params = StdioServerParameters(command=exe, args=["mcp"], env={"STUDIO_PORT": "18765"})
    async with Client(params) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert tools["run"].input_schema["required"] == ["selection"]
        invalid = await client.call_tool("run", {"selection": "absent"})
        assert invalid.is_error, invalid.content
        assert "Unknown scenario or queue full" in invalid.content[0].text
        invalid_id = await client.call_tool("show", {"id": "short"})
        assert invalid_id.is_error and "Invalid run ID" in invalid_id.content[0].text
        result = await client.call_tool("run", {"selection": "reschedule", "change": "sdk-check"})
        assert not result.is_error, result.content
        id = json.loads(result.content[0].text)["ids"][0]
        for _ in range(60):
            status = await client.call_tool("show", {"id": id})
            assert not status.is_error, status.content
            row = json.loads(status.content[0].text)
            if not row["busy"]:
                break
            await asyncio.sleep(0.1)
        assert row["verdict"] == "fail" and row["actor"] == "mcp"
        gate = await client.call_tool("verification", {"id": id})
        assert not gate.is_error and json.loads(gate.content[0].text)["decision"] == "block"
        cli = await asyncio.to_thread(
            subprocess.check_output, [exe, "show", id], env={**os.environ, "STUDIO_PORT": "18765"}
        )
        assert json.loads(cli) == row
        print(json.dumps(row))


asyncio.run(main())
