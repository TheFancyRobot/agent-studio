import os
import subprocess

import pytest
from fastapi.testclient import TestClient

from agent_studio import checkouts, workspace_git
from agent_studio.api import create_app
from agent_studio.workspace import init


def test_git_timeout_has_separate_guidance(tmp_path, monkeypatch):
    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(["git", "private"], 15)

    monkeypatch.setattr(checkouts.subprocess, "check_output", timed_out)
    with pytest.raises(
        ValueError, match=r"^Git took too long\. Review this checkout in your Git client\.$"
    ):
        checkouts.git(tmp_path, "status")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    root = tmp_path / "agent project"
    checkouts.initialize(root)
    init(root, plaintext=True, split=True)
    git(root, "config", "user.name", "Test author")
    git(root, "config", "user.email", "studio@example.invalid")
    return root


def git(root, *args):
    return checkouts.git(root, *args).decode().strip()


def client(root):
    return TestClient(create_app(root), base_url="http://127.0.0.1")


def status(api):
    return api.get("/api/git").raise_for_status().json()


def read(api, path, state=None):
    return api.get(
        "/api/git/diff", params={"path": path, "revision": (state or status(api))["revision"]}
    )


def commit(repo, message="initial"):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


def test_new_and_detached_branches_and_a_new_file(repo, monkeypatch):
    file = repo / "repair desk.md"
    file.write_text("Hello")
    monkeypatch.setenv("GIT_DIR", "/missing")
    with client(repo) as api:
        new = status(api)
        assert new["branch"] == git(repo, "branch", "--show-current") and new["commit"] is None
        assert {r["path"] for r in new["files"]} == {
            file.name,
            ".gitignore",
            "studio.config.yml",
        }
        assert "+Hello\n\\ No newline" in read(api, file.name).json()["unstaged"]
        assert ".agent-studio/" in read(api, ".gitignore").json()["unstaged"]
        (repo / ".gitignore").write_bytes(b".private\r\n")
        assert "+.private\r" in read(api, ".gitignore").json()["unstaged"]
        file.write_text("Hello\u2028world\n")
        result = read(api, file.name, new).json()["unstaged"]
        assert "+Hello\u2028world" in result and "No newline" not in result
        commit(repo)
        assert not status(api)["files"]
        assert read(api, file.name, new).status_code == 422
        git(repo, "switch", "-qc", "(detached)")
        assert status(api)["branch"] == "(detached)"
        git(repo, "switch", "--detach", "-q")
        detached = status(api)
        assert detached["commit"] == git(repo, "rev-parse", "HEAD")
        assert detached["branch"] is None


def test_review_versions_without_changing_the_index_or_running_diff_drivers(repo):
    file = repo / "assistant.md"
    file.write_text("first\n")
    commit(repo)
    file.write_text("second\n")
    git(repo, "add", "--", file.name)
    file.write_text("third\n")
    git(repo, "config", "diff.external", "nonexistent-command")
    with client(repo) as api:
        entry = status(api)["files"][0]
        assert entry["staged"] == entry["unstaged"] == "M"
        before = (repo / ".git/index").read_bytes()
        versions = read(api, file.name).json()
        assert "-first\n+second" in versions["staged"]
        assert "-second\n+third" in versions["unstaged"]
        assert "third" not in versions["staged"]
        assert (repo / ".git/index").read_bytes() == before
        file.write_text("second")
        assert "No newline at end of file" in read(api, file.name).json()["unstaged"]
        file.unlink()
        assert "+++ /dev/null" in read(api, file.name).json()["unstaged"]


def test_git_review_never_follows_links_or_reads_private_or_unlisted_paths(repo):
    outside = repo.parent / "outside"
    outside.write_text("private marker")
    (repo / ".env").write_text("private marker")
    git(repo, "add", "-f", ".env")
    (repo / "secret.key").write_text("private marker")
    (repo / "link").symlink_to(outside)
    (repo / "hard").hardlink_to(outside)
    (repo / "a.bin").write_bytes(b"data\0private marker")
    (repo / "file\nbreak").write_text("private marker")
    with client(repo) as api:
        state = status(api)
        assert state["hidden"] == 5
        for name in (
            ".env",
            ".git/config",
            "secret.key",
            "link",
            "hard",
            "a.bin",
            "../outside",
            ":(glob)*",
            "file\nbreak",
        ):
            result = read(api, name, state)
            assert result.status_code == 422 and "private marker" not in result.text
        renamed = repo.with_name("moved")
        repo.rename(renamed)
        assert api.get("/api/git").status_code == 422
        repo.mkdir()
        (repo / ".git").mkdir()
        assert api.get("/api/git").status_code == 422


def test_conflict_and_local_upstream_counts(repo):
    file = repo / "name"
    file.write_text("base")
    commit(repo)
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-qc", "change")
    file.write_text("change")
    commit(repo, "change")
    git(repo, "switch", "-q", branch)
    git(repo, "branch", "--set-upstream-to=change")
    file.write_text("local")
    commit(repo, "local")
    with client(repo) as api:
        state = status(api)
        assert state["upstream"] == "change"
        assert state["ahead"] == state["behind"] == 1
        env = {key: v for key, v in os.environ.items() if not key.startswith(("GIT_", "STUDIO_"))}
        conflict = subprocess.run(["git", "merge", "change"], check=False, cwd=repo, env=env)
        assert conflict.returncode == 1
        state = status(api)
        assert state["conflicts"] == 1 and state["files"][0]["conflict"]
        assert read(api, "name").status_code == 422
        assert "<<<<<<<" in file.read_text()


def test_non_git_workspace_has_no_git_view(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    root = tmp_path / "legacy"
    init(root, plaintext=True)
    with client(root) as api:
        assert api.get("/api/git").status_code == 422


def test_recreated_path_retains_both_sides_of_a_staged_deletion(repo):
    file = repo / "again"
    file.write_text("original")
    commit(repo)
    git(repo, "rm", "-q", file.name)
    file.write_text("back")
    with client(repo) as api:
        (change,) = status(api)["files"]
        assert change["staged"] == "D" and change["unstaged"] == "?"
        result = read(api, file.name).json()
        assert "-original" in result["staged"] and "+back" in result["unstaged"]


def test_git_review_uses_working_tree_filters_and_preserves_ignore_endings(repo):
    (repo / ".gitattributes").write_text("*.txt text eol=crlf\n.gitignore -text\n")
    file = repo / "name.txt"
    file.write_bytes(b"first\r\nsecond\r\n")
    ignore = repo / ".gitignore"
    ignore.write_bytes(b".env\r\n.private\r\n")
    commit(repo)
    file.write_bytes(b"first\r\nthird\r\n")
    ignore.write_bytes(b".env\r\n.private\n")
    with client(repo) as api:
        change = read(api, file.name).json()["unstaged"]
        assert "-first" not in change and "-second\n+third" in change
        change = read(api, ignore.name).json()["unstaged"]
        assert "-.env" not in change and "-.private\r\n+.private" in change


def test_unstaged_diff_filters_the_validated_snapshot_without_writing_objects(repo, monkeypatch):
    (repo / ".gitattributes").write_text("*.txt text eol=crlf\n")
    file = repo / "menu.txt"
    file.write_bytes(b"original\r\n")
    commit(repo)
    file.write_bytes(b"reviewed\r\n")
    objects = git(repo, "count-objects", "-v")
    working = workspace_git._working

    def edit_after_read(workspace, path):
        snapshot = working(workspace, path)
        file.write_bytes(b"later edit\r\n")
        return snapshot

    monkeypatch.setattr(workspace_git, "_working", edit_after_read)
    with client(repo) as api:
        diff = read(api, file.name).raise_for_status().json()["unstaged"]
    assert "-original\n+reviewed" in diff and "later edit" not in diff and "\r" not in diff
    assert git(repo, "count-objects", "-v") == objects


@pytest.mark.parametrize("rule", ["", "*.txt text=auto", "*.txt text=auto eol=lf"])
def test_review_preserves_existing_crlf_in_the_index(repo, rule):
    git(repo, "config", "core.autocrlf", "false")
    file = repo / "menu.txt"
    file.write_bytes(b"first\r\nsecond\r\n")
    commit(repo)
    git(repo, "config", "core.autocrlf", "true")
    (repo / ".gitattributes").write_text(rule)
    file.write_bytes(b"first\r\nthird\r\n")
    with client(repo) as api:
        diff = read(api, file.name).raise_for_status().json()["unstaged"]
    assert "-first" not in diff and "-second\r\n+third\r" in diff


def test_review_uses_nested_attributes_and_index_fallback(repo):
    git(repo, "config", "core.autocrlf", "false")
    folder = repo / "orders"
    folder.mkdir()
    attrs = folder / ".gitattributes"
    attrs.write_text("*.txt text eol=crlf\n")
    file = folder / "menu.txt"
    file.write_bytes(b"first\r\nsecond\r\n")
    commit(repo)
    file.write_bytes(b"first\r\nthird\r\n")
    with client(repo) as api:
        attrs.unlink()
        diff = read(api, "orders/menu.txt").raise_for_status().json()["unstaged"]
        assert "-first" not in diff and "-second\n+third" in diff
        attrs.write_text("*.txt -text\n")
        diff = read(api, "orders/menu.txt").raise_for_status().json()["unstaged"]
        assert "-first" in diff and "+third\r" in diff
        (repo.parent / "copy").hardlink_to(attrs)
        assert read(api, "orders/menu.txt").status_code == 422


def test_review_directs_custom_filter_drivers_to_the_git_client(repo):
    file = repo / "menu.txt"
    file.write_text("initial\n")
    commit(repo)
    file.write_text("edit\n")
    (repo / ".gitattributes").write_text("*.txt filter=checkout-specific\n")
    with client(repo) as api:
        response = read(api, file.name)
        assert response.status_code == 422
        assert "filter" in response.json()["detail"]
