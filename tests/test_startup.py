import json
import os
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient

from agent_studio import cli, startup, storage
from agent_studio.api import create_app
from agent_studio.workspace import init


def test_serve_initializes_and_reopens_default_workspace(tmp_path, monkeypatch, capsys):
    data = tmp_path / "Dino's $HOME folder"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("STUDIO_KEY_STORE", "passphrase")
    monkeypatch.delenv("STUDIO_PORT", raising=False)
    monkeypatch.setattr(startup, "prepare_frontend", lambda: None)
    prompts = []

    def prompt(label):
        prompts.append(label)
        return "fictional startup passphrase"

    monkeypatch.setattr(storage.getpass, "getpass", prompt)

    def serve(app, *, host, port, proxy_headers, access_log=True):
        assert host == "127.0.0.1" and port > 0 and not proxy_headers
        assert access_log is False
        with TestClient(app, base_url="http://127.0.0.1") as client:
            project = client.get("/api/project").json()
            assert str(data) not in json.dumps(project)
            assert project["encrypted"] and project["unlock_mode"] == "passphrase"
            assert project["definition"]["scenarios"] == [] and not project["definition"]["suites"]

    monkeypatch.setattr(uvicorn, "run", serve)
    monkeypatch.setattr("sys.argv", ["ags", "serve"])
    assert cli.ags() is None
    assert len(prompts) == 2 and "New workspace" in prompts[0] and "Confirm" in prompts[1]
    root = data / "agent-studio" / "workspace"
    assert root.stat().st_mode & 0o077 == 0
    definition = root / "studio.config.yml"
    initial = definition.read_bytes()
    assert (root / ".git").is_dir()
    assert len(list((data / "agent-studio/workspaces").glob("*/.agent-studio/mlkem1024"))) == 1

    assert cli.ags() is None
    assert len(prompts) == 3 and "Unlock workspace" in prompts[2]
    assert definition.read_bytes() == initial
    assert not (tmp_path / "studio.yaml").exists()
    stdout = capsys.readouterr().out
    message = f"Opening workspace at {shlex.quote(str(root))}"
    assert shlex.split(message)[-1] == str(root)
    assert message in stdout and "fictional startup passphrase" not in stdout
    monkeypatch.setattr("sys.argv", ["agent-studio", "serve", str(root)])
    assert cli.main() is None
    assert message in capsys.readouterr().out


@pytest.mark.parametrize(
    "command,terms",
    [
        (["team", "reset"], ["passkeys", "invitations", "sessions", "grants", "team invite"]),
        (["remove_account"], ["project.accounts[].revision", "provider key"]),
    ],
)
def test_operator_help(command, terms, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["ags", *command, "--help"])
    with pytest.raises(SystemExit) as done:
        cli.ags()
    assert done.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    for term in terms:
        assert term in help_text


@pytest.mark.parametrize("examples", [False, True])
def test_init_examples_are_opt_in(tmp_path, monkeypatch, examples):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    tmp_path = tmp_path / "project"
    args = ["ags", "init", str(tmp_path)]
    monkeypatch.setattr("sys.argv", args + (["--examples"] if examples else []))
    assert cli.ags() is None
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        project = client.get("/api/project").json()
        definition = project["definition"]
        assert definition["project"] == "Agent tests"
        if examples:
            assert [s["id"] for s in definition["scenarios"]] == ["reschedule", "confirm"]
            assert definition["suites"] == {"booking": ["reschedule", "confirm"]}
            return
        assert definition["scenarios"] == [] and definition["suites"] == {}
        assert client.post("/api/runs", json={"selection": "booking"}).status_code == 422
        assert client.get("/api/runs").json() == []
        for members in ([], ["missing"]):
            draft = {**definition, "suites": {"test": members}}
            assert (
                client.put(
                    "/api/project", json={"revision": project["revision"], "definition": draft}
                ).status_code
                == 422
            )
        definition["scenarios"].append(
            {"id": "first", "name": "Greeting", "target": "demo", "turns": ["Hi"], "checks": []}
        )
        saved = client.put(
            "/api/project", json={"revision": project["revision"], "definition": definition}
        )
        assert saved.json()["definition"]["scenarios"][0]["id"] == "first"


@pytest.mark.parametrize("custom", [False, True])
def test_adding_examples_preserves_the_project_and_guards_the_revision(tmp_path, custom):
    init(tmp_path)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        original = client.get("/api/project").json()
        project = original
        if custom:
            definition = original["definition"]
            definition.update(project="My project", fixtures={"welcome": ["Hello"]})
            project = client.put(
                "/api/project", json={"revision": original["revision"], "definition": definition}
            ).json()
        path = "/api/project/examples"
        assert client.post(path, json={"revision": "stale"}).status_code == 422
        imported = client.post(path, json={"revision": project["revision"]}).json()
        assert imported["definition"]["suites"] == {"booking": ["reschedule", "confirm"]}
        if custom:
            assert imported["definition"]["project"] == "My project"
            assert imported["definition"]["fixtures"] == {"welcome": ["Hello"]}
        else:
            assert imported["source"] == Path("src/agent_studio/studio.yaml").read_text()
        assert client.post(path, json={"revision": imported["revision"]}).status_code == 422
        assert client.get("/api/project").json()["source"] == imported["source"]
        assert client.get("/api/runs").json() == []


def test_quickstart_and_legacy_explicit_paths(tmp_path, monkeypatch):
    cwd = tmp_path / "explicit"
    init(cwd)
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert startup.workspace_directory() == (Path.cwd(), None)

    monkeypatch.setattr(startup, "prepare_frontend", lambda: None)
    monkeypatch.setattr("sys.argv", ["ags", "serve", str(tmp_path / "missing")])
    with pytest.raises(SystemExit, match="2"):
        cli.ags()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["agent-studio", "serve"])
    with pytest.raises(SystemExit, match="2"):
        cli.main()
    assert not (tmp_path / "data").exists()


def test_existing_default_workspace_must_be_private(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    root, _ = startup.workspace_directory()
    assert root.samefile(tmp_path / "data" / "agent-studio" / "workspace")
    root.chmod(0o750)
    evidence = (root / "studio.config.yml").read_bytes()
    with pytest.raises(ValueError, match="Unsafe default workspace location"):
        startup.workspace_directory()
    assert root.stat().st_mode & 0o777 == 0o750
    assert (root / "studio.config.yml").read_bytes() == evidence

    root.chmod(0o700)
    assert startup.workspace_directory()[0].samefile(root)
    original = Path.lstat

    def different_owner(path):
        info = original(path)
        if path == root:
            return SimpleNamespace(st_uid=os.getuid() + 1, st_mode=info.st_mode)
        return info

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", different_owner)
        with pytest.raises(ValueError, match="Unsafe default workspace location"):
            startup.workspace_directory()
    target = root.with_name("other")
    root.rename(target)
    root.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="Unsafe default workspace location"):
        startup.workspace_directory()
    assert (target / "studio.config.yml").read_bytes() == evidence


def test_default_workspace_rejects_writable_or_linked_parents(tmp_path, monkeypatch):
    data = tmp_path / "data"
    app_data = data / "agent-studio"
    target = tmp_path / "other"
    target.mkdir()
    data.mkdir()
    data.chmod(0o777)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    with pytest.raises(ValueError, match="Unsafe default workspace location"):
        startup.workspace_directory()
    assert not app_data.exists()

    data.chmod(0o755)
    app_data.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="Unsafe default workspace location"):
        startup.workspace_directory()
    assert not list(target.iterdir())

    app_data.unlink()
    app_data.mkdir()
    app_data.chmod(0o775)
    with pytest.raises(ValueError, match="Unsafe default workspace location"):
        startup.workspace_directory()
    assert not list(app_data.iterdir())

    app_data.chmod(0o755)
    root, _ = startup.workspace_directory()
    assert root.samefile(app_data / "workspace")
    assert root.stat().st_mode & 0o777 == 0o700
    assert app_data.stat().st_mode & 0o777 == 0o755


def test_build_uses_editable_checkout_and_reuses_assets(tmp_path, monkeypatch):
    source = tmp_path / "checkout"
    path = source / "src" / "agent_studio" / "static"
    web = source / "web"
    web.mkdir(parents=True)
    (web / "package-lock.json").write_text("{}")
    monkeypatch.setattr(startup, "STATIC", path)
    monkeypatch.setattr(
        startup,
        "distribution",
        lambda name: SimpleNamespace(
            read_text=lambda key: json.dumps(
                {"url": source.as_uri(), "dir_info": {"editable": True}}
            )
        ),
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STUDIO_TARGET_KEY", "secret")
    monkeypatch.setattr(startup.shutil, "which", lambda name: "/node/npm")
    calls = []

    def run(command, *, cwd, env, check):
        assert cwd == web and check and "STUDIO_TARGET_KEY" not in env
        calls.append(command[1])
        if command[1] == "run":
            path.mkdir(parents=True, exist_ok=True)
            for artifact in ("index.html", "team.html", "third-party.txt"):
                (path / artifact).touch()

    monkeypatch.setattr(startup.subprocess, "run", run)
    startup.prepare_frontend()
    startup.prepare_frontend()
    assert calls == ["ci", "run"]
    os.utime(path / "index.html", (1, 1))
    startup.prepare_frontend()
    assert calls == ["ci", "run", "ci", "run"]

    monkeypatch.setattr(
        startup, "distribution", lambda name: SimpleNamespace(read_text=lambda _: None)
    )
    startup.prepare_frontend()
    (path / "index.html").unlink()
    with pytest.raises(ValueError, match="Browser assets are missing"):
        startup.prepare_frontend()
    assert calls == ["ci", "run", "ci", "run"]
