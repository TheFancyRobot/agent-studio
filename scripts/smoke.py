"""Execute the installed wheel outside the source tree, with an external target."""

import asyncio
import os
from agent_studio.storage import keygen
from pathlib import Path
import tempfile
from agent_studio import workspace


async def main():
    package = Path(workspace.__file__).parent
    for asset in ("static/index.html", "AppleSpeech.swift", "AppleSpeech.plist"):
        assert (package / asset).is_file()
    with tempfile.TemporaryDirectory() as directory:
        key = Path(directory) / "key"
        keygen(key)
        os.environ["STUDIO_KEY_FILE"] = str(key)
        root = Path(directory) / "lab"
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
