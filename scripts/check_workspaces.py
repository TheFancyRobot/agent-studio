"""Rehearse installed Git workspaces, local delivery and rollback with fictional data."""

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agent_studio import workspace

AGS = Path(sys.executable).with_name("ags")
ASSISTANT = "resources/sandbox/assistants/desk.md"


def command(env, *args):
    return subprocess.check_output(
        args, env=env, cwd=env["HOME"], text=True, timeout=45, stdin=subprocess.DEVNULL
    ).strip()


@contextmanager
def service(env, executable, *args):
    with (
        TemporaryFile() as log,
        subprocess.Popen(
            [executable, "open", *args],
            env=env,
            cwd=env["HOME"],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
        ) as process,
    ):
        try:
            deadline = time.monotonic() + 30
            while process.poll() is None and time.monotonic() < deadline:
                match = re.search(
                    rb"Open http://127\.0\.0\.1:(\d+)/", os.pread(log.fileno(), 4096, 0)
                )
                if match:
                    url = f"http://127.0.0.1:{int(match[1])}/api/"
                    try:
                        httpx.get(url + "project", trust_env=False).raise_for_status()
                    except httpx.ConnectError:
                        pass
                    else:
                        break
                time.sleep(0.1)
            else:
                raise RuntimeError(os.pread(log.fileno(), 4096, 0).decode(errors="replace"))
            with httpx.Client(
                base_url=url,
                trust_env=False,
                timeout=45,
                event_hooks={"response": [httpx.Response.raise_for_status]},
            ) as api:
                yield api
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                raise


def demo(api, key):
    result = api.post("runs", json={"selection": "confirm", "change": "fictional", "key": key})
    (run_id,) = result.json()["ids"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        run = api.get("runs/" + run_id).json()
        if not run["busy"]:
            assert run["verdict"] == "pass"
            return run
        time.sleep(0.1)
    raise TimeoutError("The demo did not finish")


def check_original(api, run, revision):
    project = api.get("project").json()
    assert project["encrypted"] and project["revision"] == revision
    assert project["pins"]["confirm"]["id"] == run["id"]
    assert demo(api, "first") == run
    assert len(api.get("runs").json()) == 1


async def check_clients(env, api):
    server = StdioServerParameters(command=str(AGS), args=["mcp"], cwd=env["HOME"], env=env)
    async with (
        asyncio.timeout(30),
        stdio_client(server) as streams,
        ClientSession(*streams) as session,
    ):
        await session.initialize()
        for name, field in (("project", "revision"), ("resources", "mapping_revision")):
            result = await session.call_tool(name, {})
            assert not result.is_error
            expected = api.get(name).json()[field]
            assert json.loads(result.content[0].text)[field] == expected
            assert json.loads(command(env, AGS, name))[field] == expected


def edit(api):
    def revision():
        return api.get("git").json()["revision"]

    api.post("git/branches", json={"revision": revision(), "name": "review"})
    body = {
        "target": {
            "provider": "vapi",
            "environment": "dev",
            "kind": "assistants",
            "id": "desk",
            "extension": ".md",
        },
        "source": "---\nname: Desk\n---\nWelcome.\n",
        "edit_revision": api.get("resources").json()["edit_revision"],
    }
    preview = api.post("resources/preview", json=body).json()
    path = preview["path"]
    assert path == ASSISTANT and "+Welcome." in preview["diff"]
    api.put("resources", json={**body, "preview_revision": preview["preview_revision"]})
    change = {"revision": revision(), "path": path}
    diff = api.get("git/diff", params=change).json()
    assert "+Welcome." in diff["unstaged"]
    api.post(
        "git/index", json={**change, "action": "stage", "file_revision": diff["file_revision"]}
    )
    commit = {"revision": revision(), "paths": [path], "message": "Add a fictional desk"}
    review = api.post("git/commit/preview", json=commit).json()
    assert [f["path"] for f in review["files"]] == [path]
    return api.post(
        "git/commit", json={**commit, "preview_revision": review["preview_revision"]}
    ).json()["commit"]


def pull(api, head):
    revision = api.get("git").json()["revision"]
    api.post("git/branches", json={"revision": revision, "name": "review"})
    revision = api.get("git").json()["revision"]
    plan = api.post("git/fetch", json={"revision": revision}).json()
    assert plan["action"] == "pull" and plan["remote"] == head and plan["paths"] == [ASSISTANT]
    transfer = {name: plan[name] for name in ("revision", "preview_revision", "action")}
    applied = api.post("git/transfer", json=transfer).json()
    assert applied["commit"] == head


def exercise(lab, previous):
    env = {
        "HOME": str(lab),
        "PATH": os.environ["PATH"],
        "XDG_DATA_HOME": str(lab / "original-data"),
        "STUDIO_KEY_FILE": str(lab / "original.key"),
    }
    original = lab / "original"
    command(env, previous, "keygen", env["STUDIO_KEY_FILE"])
    command(
        env,
        previous,
        "init",
        original,
        "--examples",
        "--provider",
        "vapi",
        "--template",
        "lightweight",
        "--org",
        "sandbox",
    )
    seed = ("git", "-C", original)
    command(env, *seed, "config", "user.name", "Studio rehearsal")
    command(env, *seed, "config", "user.email", "demo@example.invalid")
    command(env, *seed, "add", "-A")
    command(env, *seed, "commit", "-qm", "Fictional workspace")
    command(env, *seed, "branch", "-M", "source")
    seed_head = command(env, *seed, "rev-parse", "HEAD")
    with service(env, previous, original) as api:
        run = demo(api, "first")
        api.post("runs/" + run["id"] + "/pin", json={})
        revision = api.get("project").json()["revision"]
        check_original(api, run, revision)
    command(env, previous, "backup-key", original, "--output", lab / "recovery.key")
    (record,) = json.loads(command(env, previous, "workspace", "list"))
    assert Path(record["private"]).is_relative_to(env["XDG_DATA_HOME"])
    print("Encrypted Git workspace and backup passed", flush=True)

    def restore(stage, executable):
        root = lab / stage
        data = lab / (stage + "-data")
        shutil.copytree(original, root)
        shutil.copytree(env["XDG_DATA_HOME"], data)
        restored = {**env, "XDG_DATA_HOME": str(data), "STUDIO_KEY_FILE": str(lab / "recovery.key")}
        command(restored, executable, "workspace", "relink", record["id"], root)
        assert command(restored, "git", "-C", root, "branch", "--show-current") == "source"
        assert command(restored, "git", "-C", root, "rev-parse", "HEAD") == seed_head
        assert not command(restored, "git", "-C", root, "status", "--porcelain")
        assert not (root / ASSISTANT).exists()
        return root, restored

    root, active = restore("candidate", AGS)
    remote, clone, linked = lab / "ci.git", lab / "clone", lab / "linked"
    command(active, "git", "init", "-q", "--bare", "--template=", "-b", "source", remote)

    def git(*args):
        return command(active, "git", "-C", root, *args)

    git("remote", "add", "origin", remote)
    git("push", "-qu", "origin", "source")
    command(active, AGS, "workspace", "clone", remote, clone, "--branch", "source")
    git("worktree", "add", "-qb", "parallel", linked)
    policy = lab / "delivery.yml"
    target = {
        "type": "vapi",
        "provider": "vapi",
        "environment": "dev",
        "org": "sandbox",
        "account": "fictional",
        "mode": "ci",
        "branch": "review",
        "remote": str(remote),
    }
    policy.write_text(json.dumps({"version": 1, "checkout": str(root), "targets": {"lab": target}}))
    policy.chmod(0o600)

    def fresh_key(name):
        path = lab / name
        command(active, AGS, "keygen", path)
        return {**active, "STUDIO_KEY_FILE": str(path)}

    with (
        service(active, AGS, root, "--git-remote", "origin", "--delivery-policy", policy) as api,
        service(fresh_key("clone.key"), AGS, clone, "--git-remote", "origin") as other,
        service(fresh_key("linked.key"), AGS, linked) as parallel,
    ):
        check_original(api, run, revision)
        ports = {client.base_url.port for client in (api, other, parallel)}
        assert len(ports) == 3 and {r["port"] for r in api.get("workspaces").json()} == ports
        for client in (other, parallel):
            project = client.get("project").json()
            assert project["encrypted"] and project["revision"] == revision
            assert not project["pins"] and not client.get("runs").json()
        head = edit(api)
        cli = {**active, "STUDIO_PORT": str(api.base_url.port)}
        del cli["STUDIO_KEY_FILE"]
        asyncio.run(check_clients(cli, api))
        delivery = (AGS, "workspace", "delivery", "lab", "handoff")
        plan = json.loads(command(cli, *delivery))
        assert plan["commit"] == head and plan["destination"] == str(remote)
        assert not git("ls-remote", "origin", "refs/heads/review")
        command(cli, *delivery, "--apply", plan["preview_revision"])
        assert git("ls-remote", "origin", "refs/heads/review").split()[0] == head
        assert not (clone / ASSISTANT).exists()
        pull(other, head)
        assert (clone / ASSISTANT).read_bytes() == (root / ASSISTANT).read_bytes()
        assert not (linked / ASSISTANT).exists()
        branches = api.get("git/branches").json()
        for name in ("source", "review"):
            switch = {
                "name": name,
                "target": branches[name],
                "revision": api.get("git").json()["revision"],
            }
            api.post("git/branches", json=switch)
            assert (root / ASSISTANT).exists() == (name == "review")
            check_original(api, run, revision)
        second = demo(api, "second")
        assert second["id"] != run["id"]
        assert not other.get("runs").json() and not parallel.get("runs").json()
    print(
        "Three checkout services, CLI, REST, MCP, local CI handoff, pull and branch switches passed",
        flush=True,
    )
    with service(active, AGS, "--id", record["id"]) as api:
        assert api.get("git").json()["commit"] == head
        assert demo(api, "second") == second and len(api.get("runs").json()) == 2
        assert api.get("project").json()["pins"]["confirm"]["id"] == run["id"]
    for folder in (root, clone, linked, original):
        assert not (folder / ".agent-studio").exists()
        assert not command(active, "git", "-C", folder, "status", "--porcelain")
    restored, rollback = restore("rollback", previous)
    with service(rollback, previous, restored) as api:
        check_original(api, run, revision)
    print("Restart and rollback from the untouched snapshot passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--previous", type=Path, help="Trusted ags executable from an older Git-capable wheel"
    )
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run with assertions enabled.")
    package = distribution("agent-studio").locate_file("agent_studio").resolve()
    if package != Path(workspace.__file__).resolve().parent or not package.is_relative_to(
        Path(sys.prefix).resolve()
    ):
        parser.error("Run with the installed candidate wheel, outside the source environment.")
    previous = args.previous.absolute() if args.previous else AGS
    if args.previous and previous.samefile(AGS):
        parser.error("Supply a separate previous installation or omit --previous.")
    with TemporaryDirectory() as directory:
        exercise(Path(directory).resolve(), previous)


if __name__ == "__main__":
    main()
