"""Execute the installed wheel outside the source tree, with an external target."""

import asyncio
import os
import tempfile
from pathlib import Path

from agent_studio import workspace
from agent_studio.plugins import discover
from agent_studio.storage import keygen


async def main():
    package = Path(workspace.__file__).parent
    for asset in ("static/index.html", "AppleSpeech.swift", "AppleSpeech.plist"):
        assert (package / asset).is_file()
    [echo] = [row for row in discover() if row.get("manifest", {}).get("id") == "echo"]
    assert echo["status"] == "compatible"
    assert echo["manifest"]["capabilities"] == [
        "target",
        "inference",
        "judge",
        "simulator",
        "evaluator",
        "reporter",
        "integration",
    ]
    with tempfile.TemporaryDirectory() as directory:
        key = Path(directory) / "key"
        keygen(key)
        os.environ["STUDIO_KEY_FILE"] = str(key)
        root = Path(directory) / "lab"
        workspace.init(root, examples=True)
        os.environ.pop("STUDIO_TARGET_KEY", None)
        os.environ["STUDIO_TARGET_URL"] = "plugin:echo"
        os.environ["STUDIO_TARGET_MODEL"] = "echo"
        os.environ["STUDIO_REPORTER_PLUGIN"] = "echo"
        os.environ["STUDIO_INTEGRATION_PLUGIN"] = "echo"
        os.environ["STUDIO_EVALUATOR_PLUGIN"] = "echo"
        for role in ("JUDGE", "CALLER"):
            for key in ("MODEL", "KEY", "KEY_SOURCE", "URL"):
                os.environ.pop(f"STUDIO_{role}_{key}", None)
            os.environ[f"STUDIO_{role}_PLUGIN"] = "echo"
        w = workspace.Workspace(root)
        try:
            for target in ("echo", "chat"):
                id = w.launch("confirm", "smoke", target, False, None)[0]
                await w.jobs[id]
                run = w.get(id)
                assert run["execution"] == "completed"
                events = run["attempts"][0]["events"]
                assert events[1]["text"] == events[0]["text"]
            p = w.project()
            scenario = p["definition"]["scenarios"][1]
            scenario.update(
                persona="Follow-up",
                checks=[
                    {"name": "Echo", "kind": "judge", "expect": "Follow-up"},
                    {"name": "Count", "kind": "evaluator", "expect": "2"},
                ],
            )
            w.save(p["revision"], None, p["definition"])
            id = w.launch("confirm", "roles", "echo", False, None)[0]
            await w.jobs[id]
            original = w.get(id)
            assert original["verdict"] == "pass"
            assert original["grades"][0]["policy"]["evaluator"]["model"] == "evaluator:echo"
            assert original["caller"]["model"] == "simulator:echo"
            assert original["grades"][0]["policy"]["judge"]["model"] == "judge:echo"
            assert len(original["attempts"][0]["events"]) == 4
            w.rejudge(id)
            await w.jobs[id]
            assert w.get(id)["attempts"] == original["attempts"]
            assert w.get(id)["grades"][1]["verdict"] == "pass"
            preview = await w.preview_report(id)
            assert preview["text"] == "Decision pass. Passed 1. Failed 0. Incomplete 0."
            assert await w.publish_report(id, preview["token"]) == {
                "request_id": preview["request_id"]
            }
        finally:
            await w.stop()


asyncio.run(main())
