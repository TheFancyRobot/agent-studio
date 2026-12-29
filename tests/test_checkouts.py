import json
import os
import subprocess

import pytest

from agent_studio import checkouts, cli, storage
from agent_studio.workspace import Workspace, init


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Studio Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "studio@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Studio Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "studio@example.invalid")
    return tmp_path / "service repo"


def git(path, *args):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_") or k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))
    }
    return subprocess.check_output(["git", "-C", path, *args], text=True, env=env).strip()


def command(monkeypatch, *args):
    with monkeypatch.context() as patch:
        patch.setattr("sys.argv", ["ags", *map(str, args)])
        return cli.ags()


def registered(monkeypatch, capsys):
    capsys.readouterr()
    assert command(monkeypatch, "workspace", "list") is None
    return json.loads(capsys.readouterr().out)


async def test_checkout_isolation_restart_and_linked_worktree(repo, monkeypatch, capsys):
    assert command(monkeypatch, "init", repo, "--examples") is None
    assert (repo / ".git").is_dir()
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "Fictional examples")
    other = repo.with_name("other")
    git(repo, "worktree", "add", "-qb", "test", str(other))
    clone = repo.with_name("clone")
    git(repo, "clone", "-q", ".", str(clone))
    first, second, third = Workspace(repo), Workspace(other), Workspace(clone)
    try:
        assert len({w.directory for w in (first, second, third)}) == 3
        assert all(w.encrypted for w in (first, second, third))
        with pytest.raises(ValueError, match="in use"):
            Workspace(repo)
        (run,) = first.launch("confirm", "private-marker", None, False, "client-key")
        await first.jobs[run]
        first.pin(run)
        assert not second.history() and not third.project()["pins"]
        assert first.directory.is_relative_to(repo.parent / "data" / "agent-studio")
        assert first.directory.stat().st_mode & 0o077 == 0
        assert b"private-marker" not in (first.directory / storage.DATABASE).read_bytes()
        assert str(repo) not in json.dumps(first.project())
        assert len(registered(monkeypatch, capsys)) == 3
    finally:
        for w in (first, second, third):
            await w.stop()
    git(repo, "switch", "-qc", "new-branch")
    restored = Workspace(repo)
    try:
        assert restored.get(run)["change"] == "private-marker"
        assert restored.project()["pins"]["confirm"]["id"] == run
    finally:
        await restored.stop()
    for path in (repo, other, clone):
        assert git(path, "status", "--porcelain") == ""
        assert not (path / ".agent-studio").exists()


def test_moved_and_replaced_checkout_requires_relink(repo, monkeypatch, capsys):
    assert command(monkeypatch, "init", repo) is None
    (record,) = registered(monkeypatch, capsys)
    moved = repo.with_name("moved")
    repo.rename(moved)
    with pytest.raises(ValueError, match="relink"):
        Workspace(moved)
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "studio.config.yml").write_bytes((moved / "studio.config.yml").read_bytes())
    with pytest.raises(ValueError, match="relink"):
        Workspace(repo)
    assert command(monkeypatch, "workspace", "relink", record["id"], moved) is None
    with storage.storage(moved) as (_, encrypted):
        assert encrypted
        assert command(monkeypatch, "workspace", "relink", record["id"], repo) == 2
    (updated,) = registered(monkeypatch, capsys)
    assert updated["id"] == record["id"]
    assert updated["path"] == str(moved.resolve())


def test_private_storage_backup_and_rotation(repo, monkeypatch, tmp_path):
    assert command(monkeypatch, "init", repo, "--plaintext") is None
    storage.encrypt(repo, tmp_path / "old")
    assert (tmp_path / "old" / ".agent-studio" / storage.DATABASE).is_file()
    w = Workspace(repo)
    w.resources.close()
    for unsafe in (repo, w.directory.parent):
        with pytest.raises(ValueError, match="outside"):
            storage.backup_key(repo, unsafe / "secret.key")
        with pytest.raises(ValueError, match="outside"):
            storage.rotate_key(repo, unsafe / "backup")
        with pytest.raises(ValueError, match="outside"):
            storage.rotate_key(repo, tmp_path / "backup", unsafe / "secret.key")
    storage.backup_key(repo, tmp_path / "old.key")
    storage.rotate_key(repo, tmp_path / "backup", tmp_path / "new.key")
    monkeypatch.setenv("STUDIO_KEY_FILE", str(tmp_path / "old.key"))
    with storage.storage(tmp_path / "backup") as (_, encrypted):
        assert encrypted
    monkeypatch.setenv("STUDIO_KEY_FILE", str(tmp_path / "new.key"))
    with storage.storage(repo) as (_, encrypted):
        assert encrypted
    assert not (repo / ".agent-studio").exists()
    assert not (repo / storage.STAGING).exists()


def test_preserve_untracked_legacy_history_and_reject_tracked(repo, monkeypatch, capsys):
    init(repo)
    git(repo, "init", "-q")
    w = Workspace(repo)
    w.resources.close()
    assert w.directory == repo / ".agent-studio"
    assert registered(monkeypatch, capsys) == []
    git(repo, "add", "-f", ".agent-studio")
    with pytest.raises(ValueError, match="tracked"):
        Workspace(repo)


def test_no_implicit_git_init_or_overwrite(repo, monkeypatch):
    repo.mkdir()
    original = repo / "README.md"
    original.write_text("existing project")
    assert command(monkeypatch, "init", repo) == 2
    assert list(repo.iterdir()) == [original]
    git(repo, "init", "-q")
    assert command(monkeypatch, "init", repo) is None
    assert original.read_text() == "existing project"
    assert command(monkeypatch, "init", repo) == 2


def test_unsafe_state_and_checkout_links(repo, monkeypatch, tmp_path):
    repo.mkdir()
    git(repo, "init", "-q")
    monkeypatch.setenv("XDG_DATA_HOME", str(repo / "private"))
    with pytest.raises(ValueError, match="outside"):
        init(repo)
    assert not (repo / "private").exists()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    registry = tmp_path / "data" / "agent-studio" / "workspaces"
    registry.parent.mkdir(parents=True)
    registry.symlink_to(repo)
    with pytest.raises(ValueError, match="Unsafe|outside"):
        init(repo)
    registry.unlink()
    (repo / "studio.yaml").symlink_to(tmp_path / "private.yml")
    with pytest.raises(ValueError, match="linked"):
        Workspace(repo)


def test_failed_creation_is_retryable_and_lost_history_is_not_replaced(repo, monkeypatch, capsys):
    monkeypatch.setenv("STUDIO_KEY_STORE", "passphrase")
    monkeypatch.setattr(storage, "_prompt", lambda _: "short")
    assert command(monkeypatch, "init", repo) == 2
    assert not os.path.lexists(repo / "studio.config.yml")
    assert registered(monkeypatch, capsys) == []
    registry = repo.parent / "data/agent-studio/workspaces"
    (registry / ".pending-interrupted").mkdir(mode=0o700)
    monkeypatch.setenv("STUDIO_KEY_STORE", "keyring")
    assert command(monkeypatch, "init", repo) is None
    w = Workspace(repo)
    w.resources.close()
    w.directory.rename(w.directory.with_name("saved"))
    with pytest.raises(ValueError, match="Restore"):
        Workspace(repo)
    assert not w.directory.exists()


def test_live_checkout_replacement_cannot_use_old_workspace(repo, monkeypatch, tmp_path):
    assert command(monkeypatch, "init", repo, "--examples", "--single-file") is None
    w = Workspace(repo)
    try:
        project = w.project()
        external = tmp_path / "external.yaml"
        w.path.rename(external)
        w.path.symlink_to(external)
        with pytest.raises(ValueError, match="unlinked"):
            w.project()
        with pytest.raises(ValueError, match="unlinked"):
            w.save(project["revision"], project["source"] + "\n", None)
        assert external.read_text() == project["source"]
        w.path.unlink()
        repo.rename(tmp_path / "original")
        repo.mkdir()
        git(repo, "init", "-q")
        w.path.write_text(project["source"])
        with pytest.raises(ValueError, match="Checkout changed"):
            w.launch("confirm", "", None, False, None)
        assert not w.history()
    finally:
        w.resources.close()


def test_nested_checkout_only_preserves_untracked_legacy_history(repo, monkeypatch):
    child = repo / "legacy"
    init(child)
    git(repo, "init", "-q")
    with storage.storage(child) as (_, encrypted):
        assert encrypted
    git(child, "add", "-f", ".agent-studio")
    with pytest.raises(ValueError, match="tracked"):
        Workspace(child)
    for path in (repo, repo / "new"):
        assert command(monkeypatch, "init", path, "--legacy") == 2
        assert not (path / ".agent-studio").exists()
    nested = repo / "example"
    nested.mkdir()
    (nested / "studio.yaml").write_bytes((child / "studio.yaml").read_bytes())
    with pytest.raises(ValueError, match="root"):
        Workspace(nested)
    assert not (nested / ".agent-studio").exists()


def test_case_variants_of_tracked_evidence_are_refused(repo):
    init(repo)
    git(repo, "init", "-q")
    (repo / ".agent-studio").rename(repo / ".AgEnt-StuDio")
    git(repo, "add", "-f", ".AgEnt-StuDio")
    if not (repo / ".agent-studio").exists():
        (repo / ".AgEnt-StuDio").rename(repo / ".agent-studio")
    with pytest.raises(ValueError, match="tracked"):
        Workspace(repo)


def test_open_binds_distinct_loopback_ports(repo, monkeypatch):
    import uvicorn
    from fastapi.testclient import TestClient

    monkeypatch.setattr("agent_studio.startup.prepare_frontend", lambda: None)
    monkeypatch.delenv("STUDIO_PORT", raising=False)
    other = repo.with_name("other")
    assert command(monkeypatch, "init", repo, "--examples") is None
    assert command(monkeypatch, "init", other) is None
    ports = []

    def serve(server, *, sockets):
        (listener,) = sockets
        host, port = listener.getsockname()
        assert host == "127.0.0.1" and port == server.config.port == cli.studio_port()
        assert port > 0 and port not in ports
        ports.append(port)
        with TestClient(server.config.app, base_url=f"http://{host}:{port}") as client:
            project = client.get("/api/project").raise_for_status().json()
            assert bool(project["definition"]["scenarios"]) == (len(ports) == 1)
            if len(ports) == 1:
                with monkeypatch.context() as patch:
                    patch.delenv("STUDIO_PORT")
                    assert command(patch, "open", other) is None

    monkeypatch.setattr(uvicorn.Server, "run", serve)
    assert command(monkeypatch, "open", repo) is None
    assert len(ports) == 2
    assert "STUDIO_PORT" not in os.environ


def test_ignore_swapped_while_prompting_never_writes_elsewhere(repo, monkeypatch, capsys):
    monkeypatch.setenv("STUDIO_KEY_STORE", "passphrase")
    external = repo.with_name("external")
    external.write_text("preserve")
    ignore = repo / ".gitignore"

    def prompt(_):
        if not ignore.is_symlink():
            ignore.symlink_to(external)
        return "a fictional passphrase"

    monkeypatch.setattr(storage, "_prompt", prompt)
    assert command(monkeypatch, "init", repo) == 2
    assert external.read_text() == "preserve"
    assert not (repo / "studio.config.yml").exists()
    assert registered(monkeypatch, capsys) == []


def test_evidence_in_index_only_blocks_open_and_relink(repo, tmp_path, monkeypatch, capsys):
    assert command(monkeypatch, "init", repo) is None
    (record,) = registered(monkeypatch, capsys)
    clone = tmp_path / "copy"
    clone.mkdir()
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(repo))
    git(clone, "init", "-q")
    evidence = clone / ".AgEnT-StUdIo" / "marker"
    evidence.parent.mkdir()
    evidence.write_text("test")
    git(clone, "add", "-f", ".AgEnT-StUdIo")
    evidence.unlink()
    evidence.parent.rmdir()
    with pytest.raises(ValueError, match="tracked"):
        Workspace(clone)
    with pytest.raises(ValueError, match="tracked"):
        checkouts.relink(record["id"], clone)
    assert registered(monkeypatch, capsys) == [record]


@pytest.mark.parametrize("during_wait", [False, True])
def test_relink_refuses_replacement(repo, tmp_path, monkeypatch, capsys, during_wait):
    assert command(monkeypatch, "init", repo) is None
    (record,) = registered(monkeypatch, capsys)
    replacement = tmp_path / "replacement"
    replacement.mkdir()
    git(replacement, "init", "-q")
    validate = checkouts._validate_checkout
    exclusive = checkouts.exclusive

    def swap():
        replacement.rename(tmp_path / "removed")
        replacement.mkdir()
        git(replacement, "init", "-q")

    def lock(path, *, wait=False):
        if wait and during_wait:
            swap()
        return exclusive(path, wait=wait)

    def validate_then_swap(root):
        validate(root)
        if not during_wait:
            swap()

    with monkeypatch.context() as patch:
        patch.setattr(checkouts, "exclusive", lock)
        patch.setattr(checkouts, "_validate_checkout", validate_then_swap)
        with pytest.raises(ValueError, match="changed"):
            checkouts.relink(record["id"], replacement)
    assert registered(monkeypatch, capsys) == [record]
