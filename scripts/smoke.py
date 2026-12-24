"""Execute the installed wheel outside the source tree, with an external target."""

import asyncio
import os
import re
import tempfile
from importlib.metadata import distribution
from pathlib import Path

from fastapi.testclient import TestClient

from agent_studio import workspace
from agent_studio.api import create_app
from agent_studio.plugins import discover
from agent_studio.storage import keygen


def check_license_files(package):
    dist = distribution("agent-studio")
    assert dist.locate_file("agent_studio").resolve() == package.resolve(), "Use an installed wheel"
    assert dist.metadata["License-Expression"] == "Apache-2.0"
    expected = {
        "LICENSE": ("Apache License", "Version 2.0, January 2004", "END OF TERMS AND CONDITIONS"),
        "THIRD_PARTY.md": ("# Third-party software", "/third-party.txt"),
    }
    assert set(dist.metadata.get_all("License-File", [])) == expected.keys()
    recorded = set(dist.files or ())
    [metadata] = [
        path for path in recorded if path.name == "METADATA" and path.parent.suffix == ".dist-info"
    ]
    for name, markers in expected.items():
        entry = metadata.parent / "licenses" / name
        path = dist.locate_file(entry)
        assert path.is_file(), f"Installed wheel is missing {name}"
        assert entry in recorded, f"Wheel RECORD is missing {name}"
        content = path.read_text(encoding="utf-8")
        assert all(marker in content for marker in markers), f"Unexpected contents in {name}"


def check_frontend_notice(package, root):
    with TestClient(
        create_app(root), base_url="http://127.0.0.1", follow_redirects=False
    ) as client:
        response = client.get("/third-party.txt")
    assert response.status_code == 200, f"/third-party.txt returned {response.status_code}"
    assert response.headers["content-type"].split(";")[0] == "text/plain"
    assert response.content == (package / "static" / "third-party.txt").read_bytes()
    sections = re.split(r"(?m)^(?=\S+ \d+\.\d+\.\d+\S*$)", response.text)[1:]
    for component, marker in (
        ("react", "Permission is hereby granted"),
        ("@fontsource-variable/ibm-plex-sans", "SIL OPEN FONT LICENSE Version 1.1"),
    ):
        assert any(s.startswith(component + " ") and marker in s for s in sections), component
    print("Verified installed wheel license metadata, license files and /third-party.txt.")


async def main():
    package = Path(workspace.__file__).parent
    for asset in ("static/index.html", "AppleSpeech.swift", "AppleSpeech.plist"):
        assert (package / asset).is_file()
    check_license_files(package)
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
        check_frontend_notice(package, root)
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
