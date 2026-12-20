"""Execute the installed wheel outside the source tree, with an external target."""

import asyncio
import os
import tempfile
from pathlib import Path

from agent_studio import workspace
from agent_studio.storage import keygen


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
        os.environ.pop("STUDIO_TARGET_KEY", None)
        os.environ["STUDIO_TARGET_URL"] = "plugin:echo"
        os.environ["STUDIO_TARGET_MODEL"] = "echo"
        w = workspace.Workspace(root)
        try:
            for target in ("echo", "chat"):
                id = w.launch("confirm", "smoke", target, False, None)[0]
                await w.jobs[id]
                run = w.get(id)
                assert run["execution"] == "completed"
                events = run["attempts"][0]["events"]
                assert events[1]["text"] == events[0]["text"]
        finally:
            await w.stop()


asyncio.run(main())
