import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient

from agent_studio import cli, startup, storage
from agent_studio.workspace import init


def test_serve_initializes_and_reopens_default_workspace(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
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

    def serve(app, *, host, port, proxy_headers):
        assert host == "127.0.0.1" and port > 0 and not proxy_headers
        with TestClient(app, base_url="http://127.0.0.1") as client:
            project = client.get("/api/project").json()
            assert project["encrypted"] and project["unlock_mode"] == "passphrase"

    monkeypatch.setattr(uvicorn, "run", serve)
    monkeypatch.setattr("sys.argv", ["ags", "serve"])
    assert cli.ags() is None
    assert len(prompts) == 2 and "New workspace" in prompts[0] and "Confirm" in prompts[1]
    root = data / "agent-studio" / "workspace"
    assert root.stat().st_mode & 0o077 == 0
    definition = root / "studio.yaml"
    initial = definition.read_bytes()
    assert (root / ".agent-studio" / "mlkem1024").is_file()

    assert cli.ags() is None
    assert len(prompts) == 3 and "Unlock workspace" in prompts[2]
    assert definition.read_bytes() == initial
    assert not (tmp_path / "studio.yaml").exists()
    stdout = capsys.readouterr().out
    assert str(root) in stdout and "fictional startup passphrase" not in stdout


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
    root = tmp_path / "data" / "agent-studio" / "workspace"
    root.mkdir(parents=True, mode=0o750)
    init(root)
    evidence = (root / "studio.yaml").read_bytes()
    with pytest.raises(ValueError, match="Unsafe default workspace location"):
        startup.workspace_directory()
    assert root.stat().st_mode & 0o777 == 0o750
    assert (root / "studio.yaml").read_bytes() == evidence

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
    assert (target / "studio.yaml").read_bytes() == evidence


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
