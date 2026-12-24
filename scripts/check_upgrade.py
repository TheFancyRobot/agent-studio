"""Exercise two trusted installed wheels on disposable, encrypted demo history."""

import argparse
import asyncio
import inspect
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


async def exercise(stage):
    from agent_studio.storage import backup_key, keygen
    from agent_studio.workspace import Workspace, init

    if stage not in {"original", "candidate", "rollback"}:
        raise ValueError("Unknown exercise")
    root = Path.cwd() / stage
    seed = stage == "original"
    if seed:
        keygen(Path(os.environ["STUDIO_KEY_FILE"]))
        if "examples" in inspect.signature(init).parameters:
            init(root, examples=True)
        else:
            init(root)  # Older wheels installed the demo by default.
    w = Workspace(root)
    try:
        assert w.encrypted
        args = ("booking", "upgrade", "demo", False, "first")
        ids = w.launch(*args)
        if seed:
            await asyncio.gather(*w.jobs.values())
            w.pin(ids[0])
        assert not w.jobs
        assert len(w.history()) == 2
        assert w.verification(ids[0])["decision"] == "block"
        snapshot = {
            "runs": [w.get(i) for i in ids],
            "pins": w.project()["pins"],
            "revision": w.project()["revision"],
        }
        evidence = Path("expected.json")
        if seed:
            evidence.write_text(json.dumps(snapshot))
        else:
            assert snapshot == json.loads(evidence.read_text())
        if stage == "candidate":
            current = w.launch("booking", "upgrade", "demo-fixed", False, "second")
            await asyncio.gather(*w.jobs.values())
            assert w.verification(current[0])["decision"] == "pass"
            assert w.compare(current[0])["baseline"] == ids[0]
            assert len(w.history()) == 4
    finally:
        await w.stop()
    if seed:
        backup_key(root, Path.cwd() / "recovery.key")
    if stage == "candidate":
        w = Workspace(root)
        try:
            assert len(w.history()) == 4
            assert w.compare(current[0])["baseline"] == ids[0]
            assert w.verification(current[0])["decision"] == "pass"
        finally:
            await w.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous_python", type=Path)
    parser.add_argument("candidate_python", type=Path)
    args = parser.parse_args()
    previous = args.previous_python.absolute()
    candidate = args.candidate_python.absolute()
    env = {k: v for k, v in os.environ.items() if not k.startswith("STUDIO_")}
    try:
        old, new = (
            json.loads(
                subprocess.check_output(
                    [
                        python,
                        "-I",
                        "-c",
                        """
import json
import sys
from importlib.metadata import distribution
from agent_studio import workspace

metadata = distribution("agent-studio").read_text("direct_url.json")
editable = json.loads(metadata or "{}").get("dir_info", {}).get("editable", False)
print(json.dumps([sys.prefix, workspace.__file__, editable]))
""",
                    ],
                    env=env,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=10,
                )
            )
            for python in (previous, candidate)
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        parser.error("Install a separate Agent Studio wheel in each virtual environment.")
    if Path(old[0]).samefile(new[0]):
        parser.error("Use two different virtual environments.")
    if Path(old[1]).resolve() == Path(new[1]).resolve():
        parser.error("Install a separate Agent Studio wheel in each virtual environment.")
    for prefix, module, editable in (old, new):
        if editable or not Path(module).resolve().is_relative_to(Path(prefix).resolve()):
            parser.error("Install a separate Agent Studio wheel in each virtual environment.")
    with TemporaryDirectory() as directory:
        lab = Path(directory)
        for stage, python in [
            ("original", previous),
            ("candidate", candidate),
            ("rollback", previous),
        ]:
            if stage != "original":
                shutil.copytree(lab / "original", lab / stage)
            key = "original.key" if stage == "original" else "recovery.key"
            subprocess.run(
                [
                    python,
                    "-I",
                    "-c",
                    "import asyncio, runpy, sys; asyncio.run(runpy.run_path(sys.argv[1])['exercise'](sys.argv[2]))",
                    Path(__file__).absolute(),
                    stage,
                ],
                cwd=lab,
                env={**env, "STUDIO_KEY_FILE": str(lab / key)},
                check=True,
                timeout=60,
            )
            print(f"{stage} passed", flush=True)


if __name__ == "__main__":
    main()
