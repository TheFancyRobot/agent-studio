import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_studio import checkouts, cli, definitions, starters
from agent_studio.api import create_app
from agent_studio.layouts import CONFIG, ELEVENLABS, RETELL, VAPI


@pytest.fixture
def directory(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    return tmp_path / "support"


def command(monkeypatch, *args):
    monkeypatch.setattr("sys.argv", ["ags", *map(str, args)])
    return cli.main()


@pytest.mark.parametrize("provider", ["vapi", "elevenlabs", "retell"])
def test_offline_starters(directory, provider, monkeypatch):
    args = ["--org", "repair-desk"] if provider == "vapi" else []
    assert (
        command(
            monkeypatch,
            "init",
            directory,
            "--provider",
            provider,
            "--plaintext",
            "--examples",
            *args,
        )
        is None
    )
    mapping = definitions.inspect_checkout(directory)
    assert mapping["resources"] == []
    assert "studio/scenarios/reschedule.yaml" in mapping["studio"]
    assert mapping["config"]["providers"][provider]["type"] == provider
    ignored = [".env.dev"]
    if provider == "vapi":
        assert (directory / "state/repair-desk").is_dir()
        for path in VAPI.values():
            assert (directory / "resources/repair-desk" / path).is_dir()
        ignored.append("state/repair-desk/local/baselines/key")
    elif provider == "elevenlabs":
        for kind, path in ELEVENLABS.items():
            assert (directory / path).is_dir()
            assert (directory / f"{kind}.json").read_bytes() == json.dumps(
                {kind: []}, indent=4
            ).encode()
        assert (directory / ".env.example").exists()
        ignored.append(".elevenlabs/state.json")
    else:
        for kind in RETELL:
            assert (directory / "resources/dev" / kind).is_dir()
    assert (
        checkouts.git(
            directory,
            "check-ignore",
            *ignored,
            *([".env.example"] if provider == "elevenlabs" else []),
        )
        .decode()
        .splitlines()
        == ignored
    )
    assert not checkouts.git(directory, "remote")
    assert not checkouts.git(directory, "ls-files")
    assert not (directory / ".agent-studio").exists()
    assert len(checkouts.workspaces()) == 1


def test_vapi_full_uses_only_the_pinned_tree(directory, monkeypatch):
    original = checkouts.git
    calls = []

    def template(root, *args, isolated=False):
        if not isolated:
            return original(root, *args)
        calls.append(args[2:])
        if "read-tree" in args:
            (root / "LICENSE").write_text("upstream")
            (root / ".env.example").write_text("placeholder")
            (root / ".gitignore").write_text("state/*/local/\n")
        return b""

    monkeypatch.setattr(checkouts, "git", template)
    assert (
        command(
            monkeypatch,
            "init",
            directory,
            "--provider",
            "vapi",
            "--template",
            "full",
            "--plaintext",
        )
        is None
    )
    assert [a[0] for a in calls] == ["init", "fetch", "read-tree"]
    assert calls[1][-2:] == ("https://github.com/VapiAI/gitops.git", starters.VAPI_COMMIT)
    assert calls[2][-1] == starters.VAPI_COMMIT
    assert (directory / "LICENSE").read_text() == "upstream"
    assert not (directory / "resources/dev").exists()
    assert (directory / CONFIG).is_file()
    assert not original(directory, "remote")
    assert not original(directory, "ls-files")
    assert (
        original(directory, "check-ignore", ".env.dev", ".env.example", "state/dev/local/a")
        == b".env.dev\nstate/dev/local/a\n"
    )


def test_starter_failure_leaves_no_new_checkout(directory, monkeypatch):
    def fail(*args):
        raise ValueError("offline")

    monkeypatch.setattr(starters, "_vapi_gitops", fail)
    assert command(monkeypatch, "init", directory, "--provider", "vapi", "--template", "full") == 2
    assert not directory.exists() and not checkouts.workspaces()
    for options in [
        ["vapi", "--org", "../escape"],
        ["vapi", "--org", "sandbox-"],
        ["retell", "--org", "other"],
        ["retell", "--template", "full"],
    ]:
        assert command(monkeypatch, "init", directory, "--provider", *options) == 2
        assert not directory.exists()
    checkouts.initialize(directory)
    assert command(monkeypatch, "init", directory, "--provider", "vapi") == 2
    assert command(monkeypatch, "init", directory / "nested", "--provider", "elevenlabs") == 2
    assert sorted(p.name for p in directory.iterdir()) == [".git"]
    assert not checkouts.workspaces()


def test_picker_only_lists_live_ports_with_no_paths(directory, monkeypatch):
    other = directory.with_name("other")
    for repo in (directory, other):
        assert command(monkeypatch, "init", repo, "--plaintext") is None
    private = next(
        Path(row["private"])
        for row in checkouts.workspaces()
        if row["path"] == str(other.resolve())
    )
    (private / "service").write_text("1234")
    host = "http://127.0.0.1"
    with TestClient(create_app(directory, port=1111), base_url=host) as first:
        assert first.get("/api/project").json()["checkout"] == "support"

        def listed():
            response = first.get("/api/workspaces").raise_for_status()
            assert str(directory.parent) not in response.text
            assert "private" not in response.text
            return {r["name"]: r for r in response.json()}

        rows = listed()
        assert rows["support"]["current"] and rows["support"]["port"] == 1111
        assert not rows["other"]["current"] and rows["other"]["port"] is None
        with TestClient(create_app(other, port=2222), base_url=host):
            assert listed()["other"]["port"] == 2222
            assert checkouts.registered(private.name) == other.resolve()
        assert listed()["other"]["port"] is None
        other.rename(other.with_name("moved"))
        other.symlink_to(directory)
        with pytest.raises(ValueError, match="relink"):
            checkouts.registered(private.name)
    assert command(monkeypatch, "open", "--id", "unknown") == 2


def test_changed_selection_rejected_before_unlock(directory, monkeypatch, capsys):
    from agent_studio import storage

    other = directory.with_name("other")
    for path in (directory, other):
        assert command(monkeypatch, "init", path, "--plaintext") is None
    # Force the replacement to match first, before the stale path can trigger a move error.
    replacement, selected = checkouts.workspaces()
    directory, other = Path(selected["path"]), Path(replacement["path"])
    identifier = selected["id"]

    def replace_selection():
        directory.rename(directory.with_name("moved"))
        directory.symlink_to(other)

    monkeypatch.setattr("agent_studio.startup.prepare_frontend", replace_selection)
    monkeypatch.setattr(storage, "_open", lambda *a, **kw: pytest.fail("unexpected unlock"))
    monkeypatch.setattr("sys.argv", ["ags", "open", "--id", identifier])
    assert cli.ags() == 2
    assert "Selected workspace changed" in capsys.readouterr().err
