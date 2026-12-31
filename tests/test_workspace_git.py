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
def test_review_and_stage_preserve_existing_crlf_in_the_index(repo, rule):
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
        stage(api, file.name)
        actual = checkouts.git(repo, "show", ":menu.txt")
        assert not git(repo, "diff", "--name-only")
    git(repo, "reset", "-q", "HEAD", "--", file.name)
    git(repo, "add", file.name)
    assert actual == checkouts.git(repo, "show", ":menu.txt") == file.read_bytes()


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


def action(api, path, operation="stage"):
    state = status(api)
    review = read(api, path, state).raise_for_status().json()
    return {
        "action": operation,
        "path": path,
        "revision": state["revision"],
        "file_revision": review["file_revision"],
    }


def stage(api, path):
    return api.post("/api/git/index", json=action(api, path)).raise_for_status().json()


def prepare(api, paths, message="Selected files"):
    body = {"message": message, "paths": paths, "revision": status(api)["revision"]}
    preview = api.post("/api/git/commit/preview", json=body).raise_for_status().json()
    return {**body, "preview_revision": preview["preview_revision"]}, preview


def branch(api, name, *, create=False):
    return {
        "revision": status(api)["revision"],
        "name": name,
        "target": None if create else api.get("/api/git/branches").json()[name],
    }


def test_first_commit_exact_selection_preserves_staged_and_unstaged_files(repo):
    name = "desk, name"
    file = repo / name
    file.write_text("reviewed")
    with client(repo) as api:
        stage(api, name)
        stage(api, ".gitignore")
        stage(api, "studio.config.yml")
        file.write_text("later")
        body, preview = prepare(api, [name, "studio.config.yml"])
        assert "+reviewed" in preview["files"][0]["diff"]
        assert "later" not in str(preview)
        for changed in (
            {"paths": [name, ".gitignore"]},
            {"message": "different"},
            {"preview_revision": "other"},
        ):
            assert api.post("/api/git/commit", json={**body, **changed}).status_code == 422
        assert status(api)["commit"] is None
        result = api.post("/api/git/commit", json=body).raise_for_status().json()
        assert result["commit"] == git(repo, "rev-parse", "HEAD")
        assert git(repo, "show", "HEAD:" + name) == "reviewed"
        assert git(repo, "diff", "--cached", "--name-only") == ".gitignore"
        assert git(repo, "diff", "--name-only") == name
        assert file.read_text() == "later"
        assert api.post("/api/git/commit", json=body).status_code == 422
        unstage = action(api, ".gitignore", "unstage")
        api.post("/api/git/index", json=unstage).raise_for_status()
        assert not git(repo, "diff", "--cached", "--name-only")
        assert (repo / ".gitignore").is_file()


def test_stage_rechecks_bytes_modes_and_service_and_unstage_keeps_working_file(repo):
    file = repo / "desk.txt"
    file.write_text("base")
    commit(repo)
    file.write_text("draft")
    with client(repo) as api:
        pending = action(api, file.name)
        file.write_text("later")
        assert api.post("/api/git/index", json=pending).status_code == 422
        file.write_text("draft")
        file.chmod(0o755)
        assert api.post("/api/git/index", json=pending).status_code == 422
        assert not git(repo, "diff", "--cached")
        pending = action(api, file.name)
    with client(repo) as api:
        assert api.post("/api/git/index", json=pending).status_code == 422
        stage(api, file.name)
        assert git(repo, "ls-files", "-s", file.name).startswith("100755 ")
        file.write_text("newer")
        api.post("/api/git/index", json=action(api, file.name, "unstage")).raise_for_status()
        assert file.read_text() == "newer" and git(repo, "show", ":" + file.name) == "base"
        file.unlink()
        stage(api, file.name)
        body, _ = prepare(api, [file.name])
        api.post("/api/git/commit", json=body).raise_for_status()
        assert not git(repo, "ls-tree", "HEAD", "--", file.name)


def test_stage_uses_reviewed_bytes_and_indexed_attributes(repo, monkeypatch):
    folder = repo / "orders"
    folder.mkdir()
    attrs = folder / ".gitattributes"
    attrs.write_text("*.txt text eol=crlf\n")
    file = folder / "menu.txt"
    file.write_bytes(b"initial\r\n")
    commit(repo)
    attrs.unlink()
    file.write_bytes(b"reviewed\r\n")
    working = workspace_git._working

    def edit_after_read(workspace, path):
        snapshot = working(workspace, path)
        file.write_bytes(b"later edit\r\n")
        return snapshot

    with client(repo) as api:
        body = action(api, "orders/menu.txt")
        monkeypatch.setattr(workspace_git, "_working", edit_after_read)
        api.post("/api/git/index", json=body).raise_for_status()
    assert checkouts.git(repo, "show", ":orders/menu.txt") == b"reviewed\n"
    assert file.read_bytes() == b"later edit\r\n"
    assert git(repo, "diff", "--cached", "--name-only") == "orders/menu.txt"


def test_stage_honors_checkout_exceptions_to_user_ignore_rules(repo):
    excludes = repo.parent / "excludes"
    excludes.write_text("*.txt\n")
    git(repo, "config", "core.excludesFile", str(excludes))
    (repo / ".gitignore").write_text("!menu.txt\n")
    (repo / "menu.txt").write_text("specials")
    (repo / "ignored.txt").write_text("private")
    with client(repo) as api:
        assert read(api, "ignored.txt").status_code == 422
        stage(api, "menu.txt")
    assert git(repo, "diff", "--cached", "--name-only") == "menu.txt"


def test_stale_index_and_commit_hooks_never_change_head(repo):
    file = repo / "tools.json"
    commit(repo)
    before = git(repo, "rev-parse", "HEAD")
    with client(repo) as api:
        file.write_text("one")
        stage(api, file.name)
        body, _ = prepare(api, [file.name])
        file.write_text("two")
        git(repo, "add", "--", file.name)
        assert api.post("/api/git/commit", json=body).status_code == 422
        hook = repo / ".git/hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\ntouch ran\n")
        hook.chmod(0o755)
        body, _ = prepare(api, [file.name])
        result = api.post("/api/git/commit", json=body)
        assert result.status_code == 422 and "hooks" in result.text
        assert not (repo / "ran").exists() and git(repo, "rev-parse", "HEAD") == before


def test_branch_validation_ignored_paths_and_worktree_safety(repo):
    commit(repo)
    start = git(repo, "branch", "--show-current")
    git(repo, "branch", "sibling")
    git(repo, "worktree", "add", "-q", str(repo.parent / "other"), "sibling")
    with client(repo) as api:

        def switch(body, code=422):
            result = api.post("/api/git/branches", json=body)
            assert result.status_code == code, result.text

        switch(branch(api, "-bad", create=True))
        switch(branch(api, "sibling"))
        switch(branch(api, "review/desk", create=True), 200)
        assert status(api)["branch"] == "review/desk"
        file = repo / "notes"
        file.write_text("pending")
        switch(branch(api, start))
        assert file.read_text() == "pending"
        file.unlink()
        body = branch(api, start)
        switch({**body, "target": "other"})
        switch(body, 200)
        assert status(api)["branch"] == start
        assert api.get("/api/project").status_code == 200
        (repo / ".env.test").write_text("fictional")
        git(repo, "add", "-f", ".env.test")
        git(repo, "commit", "-qm", "tracked in one branch")
        switch(branch(api, "review/desk"), 200)
        (repo / ".env.test").write_text("local")
        switch(branch(api, start))
        assert (repo / ".env.test").read_text() == "local"
        assert status(api)["branch"] == "review/desk"


def test_reject_branch_without_valid_project_or_with_tracked_private_data(repo):
    commit(repo)
    start = git(repo, "branch", "--show-current")
    git(repo, "switch", "-qc", "invalid")
    (repo / "studio.config.yml").write_text("invalid: [")
    commit(repo)
    git(repo, "switch", "-q", start)
    git(repo, "switch", "-qc", "history")
    (repo / ".agent-studio").mkdir()
    (repo / ".agent-studio/history").write_text("fake")
    git(repo, "add", "-f", ".agent-studio/history")
    git(repo, "commit", "-qm", "private")
    git(repo, "switch", "-q", start)
    with client(repo) as api:
        for name in ("invalid", "history"):
            assert api.post("/api/git/branches", json=branch(api, name)).status_code == 422
            assert status(api)["branch"] == start
            assert api.get("/api/project").status_code == 200
        assert not (repo / ".agent-studio").exists()


def test_staging_observes_git_filemode_settings(repo):
    git(repo, "config", "core.filemode", "false")
    tracked = repo / "existing"
    tracked.write_text("a")
    commit(repo)
    with client(repo) as api:
        for path in (tracked, repo / "new"):
            path.write_text("b")
            path.chmod(0o755)
            stage(api, path.name)
            assert git(repo, "ls-files", "-s", path.name).startswith("100644 ")


@pytest.mark.parametrize("reverse", [False, True])
def test_stage_and_commit_replacements_between_directories_and_files(repo, reverse):
    old, new = ("name/item", "name") if reverse else ("name", "name/item")
    (repo / old).parent.mkdir(exist_ok=True)
    (repo / old).write_text("old")
    commit(repo)
    (repo / old).unlink()
    if reverse:
        (repo / "name").rmdir()
    (repo / new).parent.mkdir(exist_ok=True)
    (repo / new).write_text("new")
    with client(repo) as api:
        assert {f["path"] for f in status(api)["files"]} == {old, new}
        stage(api, old)
        stage(api, new)
        body, _ = prepare(api, [new, old])
        api.post("/api/git/commit", json=body).raise_for_status()
        assert git(repo, "show", "HEAD:" + new) == "new"
        assert not git(repo, "status", "--porcelain")


def test_commit_keeps_message_whitespace_and_rejects_blanks(repo):
    with client(repo) as api:
        stage(api, "studio.config.yml")
        body, _ = prepare(api, ["studio.config.yml"], "    subject\n  body  ")
        bad = {**body, "message": "   \n"}
        bad.pop("preview_revision")
        assert api.post("/api/git/commit/preview", json=bad).status_code == 422
        api.post("/api/git/commit", json=body).raise_for_status()
        assert checkouts.git(repo, "cat-file", "commit", "HEAD").endswith(
            b"\n\n    subject\n  body  \n"
        )


def test_concurrent_commit_never_becomes_parent_or_loses_changes(repo, monkeypatch):
    from agent_studio import git_actions

    (repo / "other").write_text("old")
    commit(repo)
    (repo / "selected").write_text("for Studio")
    (repo / "other").write_text("external edit")
    with client(repo) as api:
        stage(api, "selected")
        body, _ = prepare(api, ["selected"])

        def interleave(root, *args, **kwargs):
            if args[0] in ("commit", "update-ref"):
                git(root, "commit", "-qm", "external", "--", "other")
            return checkouts.git(root, *args, **kwargs)

        monkeypatch.setattr(git_actions, "git", interleave)
        assert api.post("/api/git/commit", json=body).status_code == 422
        assert git(repo, "show", "HEAD:other") == "external edit"
        assert git(repo, "log", "-1", "--format=%s") == "external"
        assert git(repo, "diff", "--cached", "--name-only") == "selected"


def test_branch_list_skips_unsupported_ref_without_breaking_picker(repo):
    commit(repo)
    git(repo, "branch", "split\u2028name")
    git(repo, "branch", "review")
    with client(repo) as api:
        names = api.get("/api/git/branches").raise_for_status().json()
        assert "review" in names and "split\u2028name" not in names


@pytest.mark.parametrize(
    "case",
    [
        "ignored",
        "filtered",
        "sparse",
        "ignored-alias",
        "ignored-file",
        "ignored-link",
        "tracked-file",
    ],
)
def test_branch_switch_refuses_obscured_definitions(repo, case):
    directory = "CAFÉ" if case == "ignored-alias" else "examples"
    (repo / ".gitignore").write_text(directory + "\n")
    commit(repo)
    start = git(repo, "branch", "--show-current")
    git(repo, "switch", "-qc", "target")
    mapping = repo / "studio.config.yml"
    mapping.write_text(f"version: 1\nname: Example\nstudio:\n  root: {directory.lower()}\n")
    if case == "tracked-file":
        (repo / directory).write_text("file, not directory")
        git(repo, "add", "-f", directory)
    if case == "filtered":
        (repo / ".gitattributes").write_text("studio.config.yml filter=example\n")
    commit(repo)
    git(repo, "switch", "-q", start)
    if case == "ignored-file":
        (repo / directory).write_text("local file")
    elif case == "ignored-link":
        (repo / directory).symlink_to(repo.parent)
    elif case.startswith("ignored"):
        (repo / directory).mkdir()
        (repo / directory / "project.yaml").write_text("broken: [")
    if case == "sparse":
        git(repo, "update-index", "--skip-worktree", mapping.name)
    with client(repo) as api:
        assert api.get("/api/project").status_code == 200
        response = api.post("/api/git/branches", json=branch(api, "target"))
        assert response.status_code == 422
        assert status(api)["branch"] == start
        assert api.get("/api/project").status_code == 200


def test_branch_rejects_definition_aliases_before_switch(repo):
    commit(repo)
    start = git(repo, "branch", "--show-current")
    git(repo, "switch", "-qc", "target")
    (repo / "studio.config.yml").write_text("version: 1\nname: Target\nstudio: {root: project}\n")
    (repo / "PROJECT").mkdir()
    (repo / "PROJECT/project.yaml").write_text("invalid: [")
    commit(repo)
    git(repo, "switch", "-q", start)
    with client(repo) as api:
        result = api.post("/api/git/branches", json=branch(api, "target"))
        assert result.status_code == 422
        assert status(api)["branch"] == start


def test_switch_refuses_a_configured_hook_before_moving_head(repo):
    commit(repo)
    start = git(repo, "branch", "--show-current")
    git(repo, "branch", "incoming")
    git(repo, "config", "hook.greeting.command", "touch ran-configured")
    git(repo, "config", "--add", "hook.greeting.event", "pre-commit")
    git(repo, "config", "--add", "hook.greeting.event", "post-checkout")
    with client(repo) as api:
        result = api.post("/api/git/branches", json=branch(api, "incoming"))
        assert not (repo / "ran-configured").exists()
        assert result.status_code == 422 and "hooks" in result.text
        assert git(repo, "branch", "--show-current") == start


def test_switch_cannot_run_hooks_from_the_target_commit(repo):
    commit(repo)
    start = git(repo, "branch", "--show-current")
    git(repo, "switch", "-qc", "incoming")
    hooks = repo / ".githooks"
    hooks.mkdir()
    for name in ("post-checkout", "post-index-change", "reference-transaction"):
        hook = hooks / name
        hook.write_text(f"#!/bin/sh\ntouch ran-{name}\n")
        hook.chmod(0o755)
    commit(repo)
    git(repo, "switch", "-q", start)
    git(repo, "config", "core.hooksPath", ".githooks")
    with client(repo) as api:
        api.post("/api/git/branches", json=branch(api, "incoming")).raise_for_status()
        assert (hooks / "post-checkout").is_file()
        assert not list(repo.glob("ran-*"))
        assert git(repo, "config", "core.hooksPath") == ".githooks"
        # The next switch must still respect the operator's now-active hooks.
        assert api.post("/api/git/branches", json=branch(api, start)).status_code == 422
        assert git(repo, "branch", "--show-current") == "incoming"


def test_new_branch_preserves_ignored_file_created_during_switch(repo, monkeypatch):
    from agent_studio import git_actions

    note = repo / "note"
    note.write_text("original")
    with (repo / ".gitignore").open("a") as file:
        file.write("\nnote\n")
    git(repo, "add", "-f", "note")
    commit(repo)
    start = git(repo, "branch", "--show-current")

    def interleave(root, *args, **kwargs):
        if "switch" in args:
            git(root, "rm", "note")
            commit(root)
            note.write_text("private")
        return checkouts.git(root, *args, **kwargs)

    monkeypatch.setattr(git_actions, "git", interleave)
    with client(repo) as api:
        response = api.post("/api/git/branches", json=branch(api, "new", create=True))
        assert response.status_code == 422
        assert status(api)["branch"] == start
        assert note.read_text() == "private"


@pytest.mark.parametrize("reason", ["HEAD.lock", "reftable"])
def test_unsupported_head_update_leaves_files_and_index_untouched(repo, reason):
    if reason == "reftable":
        if git(repo, "rev-parse", "--show-ref-format") == "--show-ref-format":
            pytest.skip("This Git predates reftable.")
        repo = repo.parent / "reftable"
        git(repo.parent, "init", "--template=", "--ref-format=reftable", str(repo))
        init(repo, plaintext=True, split=True)
        git(repo, "config", "user.name", "Test author")
        git(repo, "config", "user.email", "studio@example.invalid")
    commit(repo)
    git(repo, "branch", "target")
    (repo / "note").write_text("local")
    commit(repo)
    before = git(repo, "rev-parse", "HEAD")
    if reason == "HEAD.lock":
        (repo / ".git/HEAD.lock").touch()
    with client(repo) as api:
        response = api.post("/api/git/branches", json=branch(api, "target"))
        assert response.status_code == 422
        assert git(repo, "rev-parse", "HEAD") == before
        assert (repo / "note").read_text() == "local"
        assert not git(repo, "status", "--short")


def test_branch_moving_before_lock_leaves_checkout_unchanged(repo, monkeypatch):
    from agent_studio import git_actions

    commit(repo)
    start = git(repo, "branch", "--show-current")
    git(repo, "branch", "target")
    git(repo, "switch", "-qc", "unreviewed")
    (repo / ".agent-studio").mkdir()
    (repo / ".agent-studio/history").write_text("private")
    git(repo, "add", "-f", ".agent-studio/history")
    git(repo, "commit", "-qm", "private")
    git(repo, "switch", "-q", start)
    original = git_actions._pin_branch

    def interleave(root, name, target):
        git(root, "branch", "-f", name, "unreviewed")
        return original(root, name, target)

    monkeypatch.setattr(git_actions, "_pin_branch", interleave)
    with client(repo) as api:
        response = api.post("/api/git/branches", json=branch(api, "target"))
        assert response.status_code == 422 and "Git changed" in response.text
        assert status(api)["branch"] == start
        assert not (repo / ".agent-studio/history").exists()


def test_target_locked_during_switch_and_released_afterwards(repo, monkeypatch):
    from agent_studio import git_actions

    commit(repo)
    git(repo, "branch", "target")
    (repo / "note").write_text("a later commit")
    commit(repo)
    attempted = []

    def interleave(root, *args, **kwargs):
        if "switch" in args:
            with pytest.raises(ValueError):
                git(root, "branch", "-f", "target", "HEAD")
            attempted.append(True)
        return checkouts.git(root, *args, **kwargs)

    monkeypatch.setattr(git_actions, "git", interleave)
    with client(repo) as api:
        plan = branch(api, "target")
        api.post("/api/git/branches", json=plan).raise_for_status()
        assert attempted and status(api)["commit"] == plan["target"]
        assert not (repo / "note").exists()
        git(repo, "update-ref", "refs/heads/target", plan["target"], plan["target"])


def test_git_write_serializes_changes_and_run_start_but_allows_reads(repo, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from agent_studio import git_actions
    from agent_studio.workspace import Workspace

    started, release, overlap = Event(), Event(), Event()

    def stage(workspace, body):
        if body.path == "first":
            started.set()
            assert release.wait(10)
        elif not release.is_set():
            overlap.set()
        return {}

    def launch(self, **kwargs):
        if not release.is_set():
            overlap.set()
        return []

    monkeypatch.setattr(git_actions, "stage", stage)
    monkeypatch.setattr(Workspace, "launch", launch)
    with client(repo) as api, ThreadPoolExecutor(max_workers=4) as pool:

        def submit(path):
            data = {"path": path, "action": "stage", "revision": "r", "file_revision": "f"}
            return pool.submit(api.post, "/api/git/index", json=data)

        first = submit("first")
        try:
            assert started.wait(5)
            second = submit("second")
            run = pool.submit(api.post, "/api/runs", json={"selection": "demo"})
            pool.submit(api.get, "/api/runs").result(timeout=5).raise_for_status()
            assert not overlap.wait(0.1)
        finally:
            release.set()
        for response in (first, second, run):
            response.result(timeout=5).raise_for_status()
