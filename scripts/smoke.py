"""Execute the installed wheel outside the source tree, with an external target."""

import asyncio
from pathlib import Path
import tempfile
from agent_studio import workspace


async def main():
    assert Path(workspace.__file__).with_name("static").joinpath("index.html").is_file()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        workspace.init(root)
        w = workspace.Workspace(root)
        try:
            id = w.launch("confirm", "smoke", "echo", False, None)[0]
            await w.jobs[id]
            run = w.get(id)
            assert run["execution"] == "completed"
            events = run["attempts"][0]["events"]
            assert events[1]["text"] == events[0]["text"]
        finally:
            await w.stop()


asyncio.run(main())
