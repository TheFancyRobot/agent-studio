import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_studio import checkouts, git_remote
from agent_studio.api import create_app
from agent_studio.workspace import init


def git(root, *args):
    return checkouts.git(root, *args).decode().strip()


def write(root, path, text="example"):
    (root / path).write_text(text)
    git(root, "add", "-f", "--", path)
    git(root, "commit", "-qm", "change " + path)


def author(root):
    git(root, "config", "user.name", "Test author")
    git(root, "config", "user.email", "studio@example.invalid")
    git(root, "config", "commit.gpgsign", "false")


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    local, bare, other = (tmp_path / name for name in ("working tree", "bare remote", "other"))
    checkouts.initialize(local)
    author(local)
    init(local, plaintext=True, split=True)
    git(local, "add", "-A")
    git(local, "commit", "-qm", "initial")
    git(local, "branch", "-M", "trunk")
    git(tmp_path, "init", "--template=", "--bare", "-b", "trunk", str(bare))
    git(local, "remote", "add", "origin", str(bare))
    git(local, "push", "-qu", "origin", "trunk")
    git_remote.clone(str(bare), other, "trunk")
    author(other)
    return local, bare, other


def client(root, remote="origin"):
    return TestClient(create_app(root, remote_name=remote), base_url="http://127.0.0.1")


def status(api):
    return api.get("/api/git").raise_for_status().json()


def fetch(api):
    return api.post("/api/git/fetch", json={"revision": status(api)["revision"]})


def transfer(api, plan, **changes):
    body = {k: plan[k] for k in ("revision", "preview_revision", "action")}
    return api.post("/api/git/transfer", json={**body, **changes})


def test_fetch_rejects_a_dangling_symbolic_tracking_ref(pair):
    root, _, other = pair
    write(other, "from upstream")
    git(other, "push")
    ref = "refs/remotes/origin/trunk"
    target = "refs/heads/old-trunk"
    git(root, "symbolic-ref", ref, target)
    with client(root) as api:
        result = fetch(api)
        assert result.status_code == 422 and "regular remote branch" in result.text
    assert git(root, "symbolic-ref", "--no-recurse", ref) == target
    assert not git(root, "for-each-ref", target)


def test_pull_and_push_advance_only_the_reviewed_branch(pair):
    root, bare, other = pair
    write(other, "from upstream")
    git(other, "push")
    with client(root) as api:
        assert status(api)["remote"] == {"name": "origin", "url": str(bare)}
        plan = fetch(api).raise_for_status().json()
        assert plan["action"] == "pull" and plan["paths"] == ["from upstream"]
        assert plan["behind"] == 1 and status(api)["behind"] == 1
        assert not (root / "from upstream").exists()
        assert transfer(api, plan, action="push").status_code == 422
        transfer(api, plan).raise_for_status()
        assert (root / "from upstream").read_text() == "example"
        assert status(api)["commit"] == plan["remote"]
        assert transfer(api, plan).status_code == 422
        assert fetch(api).json()["action"] is None
        write(root, "outgoing")
        git(root, "tag", "-a", "-m", "private tag", "local")
        git(root, "config", "push.followTags", "true")
        (root / "still local").write_text("draft")
        git(root, "add", "still local")
        plan = fetch(api).raise_for_status().json()
        assert plan["action"] == "push" and plan["paths"] == ["outgoing"]
        transfer(api, plan).raise_for_status()
        assert git(bare, "rev-parse", "trunk") == plan["local"]
        assert not git(bare, "tag")
        assert git(root, "diff", "--cached", "--name-only") == "still local"
        assert git(bare, "show", "trunk:outgoing") == "example"


def test_fetch_serialized_with_checkout_writes_while_history_stays_available(pair, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from agent_studio import git_actions

    started, release, staged = Event(), Event(), Event()
    compare = git_remote._compare

    def paused(*args):
        started.set()
        assert release.wait(10)
        return compare(*args)

    monkeypatch.setattr(git_remote, "_compare", paused)
    monkeypatch.setattr(git_actions, "stage", lambda *_: staged.set())
    with client(pair[0]) as api, ThreadPoolExecutor(max_workers=3) as pool:
        fetching = pool.submit(fetch, api)
        try:
            assert started.wait(5)
            data = {"path": "note", "action": "stage", "revision": "r", "file_revision": "f"}
            writing = pool.submit(api.post, "/api/git/index", json=data)
            pool.submit(api.get, "/api/runs").result(timeout=5).raise_for_status()
            assert not staged.wait(0.1)
        finally:
            release.set()
        fetching.result().raise_for_status()
        writing.result().raise_for_status()
        assert staged.is_set()


def test_new_branch_and_concurrent_remote_creation(pair, monkeypatch):
    root, bare, other = pair
    git(root, "switch", "-qc", "feature/topic")
    write(root, "topic")
    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        assert not plan["remote"] and plan["action"] == "push"

        def race(folder, *args, **kwargs):
            if "push" in args:
                write(other, "remote-only")
                git(other, "push", "origin", "HEAD:refs/heads/feature/topic")
            return checkouts.git(folder, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(git_remote, "git", race)
            assert transfer(api, plan).status_code == 422
        assert git(bare, "rev-parse", "feature/topic") == git(other, "rev-parse", "HEAD")
        divergent = fetch(api).json()
        assert divergent["action"] is None and divergent["ahead"] == divergent["behind"] == 1
        assert transfer(api, divergent, action="pull").status_code == 422
        git(root, "switch", "-qc", "another")
        plan = fetch(api).json()
        transfer(api, plan).raise_for_status()
        assert git(bare, "rev-parse", "another") == plan["local"]
        assert git(bare, "rev-parse", "trunk") != plan["local"]


def test_dirty_or_stale_pull_never_discards_changes(pair):
    root, _, other = pair
    write(other, "remote")
    git(other, "push")
    original = git(root, "rev-parse", "HEAD")
    with client(root) as api:
        first = fetch(api).json()
        (root / "local").write_text("unsaved")
        assert transfer(api, first).status_code == 422
        assert transfer(api, fetch(api).json()).status_code == 422
        assert (root / "local").read_text() == "unsaved"
        (root / "local").unlink()
        write(other, "next")
        git(other, "push")
        assert transfer(api, first).status_code == 422
        current = fetch(api).json()
        assert current["behind"] == 2
        assert transfer(api, current, preview_revision="stale").status_code == 422
        assert git(root, "rev-parse", "HEAD") == original
    with client(root) as api:
        assert transfer(api, current).status_code == 422
        write(other, "studio.config.yml", "broken: [")
        git(other, "push")
        assert transfer(api, fetch(api).json()).status_code == 422
        assert git(root, "rev-parse", "HEAD") == original


def test_remote_opt_in_name_destination_and_hook_guards(pair):
    root, bare, other = pair
    with client(root, None) as api:
        assert status(api)["remote"] is None and fetch(api).status_code == 422
        result = api.post(
            "/api/git/fetch", json={"revision": status(api)["revision"], "url": str(bare)}
        )
        assert result.status_code == 422
    write(root, "outgoing")
    with client(root) as api:
        plan = fetch(api).json()
        git(root, "remote", "set-url", "origin", str(other))
        assert transfer(api, plan).status_code == 422
        git(root, "remote", "set-url", "origin", str(bare))
        git(root, "remote", "set-url", "--add", "--push", "origin", str(other))
        assert fetch(api).status_code == 422
        git(root, "config", "--unset", "remote.origin.pushurl")
        hook = root / ".git/hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\ntouch ran\n")
        hook.chmod(0o755)
        assert transfer(api, plan).status_code == 422
        assert not (root / "ran").exists()
        assert git(bare, "rev-parse", "trunk") == plan["remote"]


@pytest.mark.parametrize("name", [".env", ".agent-studio", "token.pem"])
def test_no_transfer_of_private_history_even_after_deletion(pair, name):
    root, bare, _ = pair
    write(root, name)
    git(root, "rm", name)
    git(root, "commit", "-qm", "remove")
    before = git(bare, "rev-parse", "trunk")
    with client(root) as api:
        response = fetch(api)
        assert response.status_code == 422 and "private" in response.text
    assert git(bare, "rev-parse", "trunk") == before


@pytest.mark.parametrize("action", ["clone", "pull"])
def test_receiving_a_tracked_hooks_directory_does_not_execute_it(pair, monkeypatch, action):
    local, bare, other = pair
    hooks = other / ".githooks"
    hooks.mkdir()
    for name in ("post-index-change", "post-merge"):
        hook = hooks / name
        hook.write_text(f"#!/bin/sh\ntouch ran-{name}\n")
        hook.chmod(0o755)
    git(other, "add", "-f", ".githooks")
    git(other, "commit", "-qm", "Tracked hooks")
    git(other, "push")
    if action == "clone":
        monkeypatch.setenv("HOME", str(local.parent))
        git(local, "config", "--global", "core.hooksPath", ".githooks")
        target = local.parent / "copy"
        git_remote.clone(str(bare), target)
    else:
        git(local, "config", "core.hooksPath", ".githooks")
        target = local
        with client(local) as api:
            plan = fetch(api).raise_for_status().json()
            transfer(api, plan).raise_for_status()
    assert (target / ".githooks/post-index-change").is_file()
    assert not list(target.glob("ran-*"))
    assert git(target, "config", "core.hooksPath") == ".githooks"


def test_clone_and_pull_refuse_command_hooks_before_checkout(pair, monkeypatch):
    local, bare, other = pair
    monkeypatch.setenv("HOME", str(local.parent))
    marker = local.parent / "ran"
    git(local, "config", "--global", "hook.notice.command", f'touch "{marker}"')
    git(local, "config", "--global", "hook.notice.event", "reference-transaction")
    copy = local.parent / "copy"
    with pytest.raises(ValueError, match="hooks"):
        git_remote.clone(str(bare), copy)
    assert not marker.exists() and not copy.exists()
    git(local, "config", "--global", "hook.notice.event", "post-merge")
    write(other, "upstream")
    git(other, "push")
    before = git(local, "rev-parse", "HEAD")
    with client(local) as api:
        result = transfer(api, fetch(api).raise_for_status().json())
        assert result.status_code == 422 and "hooks" in result.text
        assert not marker.exists()
        assert git(local, "rev-parse", "HEAD") == before


def test_clone_reports_branch_when_a_tag_has_the_same_name(pair):
    local, bare, _ = pair
    git(bare, "tag", "trunk", "refs/heads/trunk")
    target = local.parent / "duplicate"
    assert git_remote.clone(str(bare), target)["branch"] == "trunk"


@pytest.mark.parametrize("occupied", [False, True])
def test_failed_clone_only_releases_its_own_empty_reservation(pair, monkeypatch, occupied):
    local, bare, _ = pair
    target = local.parent / "new checkout"
    rename = Path.rename

    def interrupt(path, destination):
        if destination == target:
            if occupied:
                (destination / "keep").write_text("manual edit")
            raise PermissionError("interrupted install")
        return rename(path, destination)

    monkeypatch.setattr(Path, "rename", interrupt)
    with pytest.raises(PermissionError):
        git_remote.clone(str(bare), target)
    if occupied:
        assert (target / "keep").read_text() == "manual edit"
    else:
        assert not target.exists()


def test_clone_existing_repo_protects_files_and_ignores_local_hooks(pair):
    local, bare, other = pair
    target = local.parent / "duplicate"
    result = subprocess.run(
        [str(Path(".venv/bin/ags").resolve()), "workspace", "clone", str(bare), str(target)],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_DIR": "irrelevant"},
    )
    assert result.returncode == 0, result.stderr
    assert "trunk" in result.stdout and (target / "studio.config.yml").is_file()
    assert target.stat().st_mode & 0o777 == 0o700
    assert checkouts.identity_of(target) != checkouts.identity_of(local)
    assert not git(target, "status", "--porcelain")
    with pytest.raises(ValueError, match="new directory"):
        git_remote.clone(str(bare), target)
    write(other, ".agent-studio")
    git(other, "push")
    blocked = target.parent / "blocked"
    with pytest.raises(ValueError, match="private evidence"):
        git_remote.clone(str(bare), blocked)
    assert not blocked.exists()


@pytest.mark.parametrize(
    "url",
    [
        "https://token@example.org/repo",
        "https://example.org/repo?token=secret",
        "ssh://user:pass@example.org/repo",
        "ssh://-user@example.org/repo",
        "-user@example.org:repo",
        "ext::bad",
        "-oProxyCommand=unsafe",
        "http://example.org/repo",
        "url\nother",
        "../local",
        "file:///tmp/repo",
    ],
)
def test_untrusted_url_never_echoed_or_passed_to_git(url):
    with pytest.raises(ValueError) as exc:
        git_remote.protocol(url)
    assert url not in str(exc.value)


def test_supported_transports_and_masked_credential_errors(pair):
    assert git_remote.protocol("git@example.org:work/project.git") == "ssh"
    assert git_remote.protocol("build-bot@example.org:work/project.git") == "ssh"
    assert git_remote.protocol("ssh://build-bot@example.org:22/work/project.git") == "ssh"
    assert git_remote.protocol("ssh://git@example.org:22/work/project.git") == "ssh"
    assert git_remote.protocol("https://example.org/work/project.git") == "https"
    local, _, _ = pair
    git(local, "remote", "set-url", "origin", "https://private-token@example.org/work.git")
    with pytest.raises(ValueError) as exc:
        client(local)
    assert "private-token" not in str(exc.value)


def test_https_destination_disables_url_specific_redirects(pair):
    root, _, _ = pair
    url = "https://example.invalid/org/repo=2"
    git(root, "config", f"http.{url}/.followRedirects", "true")
    query = ("config", "--get-urlmatch", "http.followRedirects", url + "/")
    assert git(root, *query) == "true"
    assert checkouts.git(root, *query, transport=git_remote._transport(url)).strip() == b"false"
    assert git(root, *query) == "true"


@pytest.mark.parametrize("operation", ["clone", "fetch"])
def test_transfers_skip_extra_bundle_destinations(pair, monkeypatch, operation):
    root, bare, other = pair
    monkeypatch.setenv("HOME", str(root.parent))
    bundle = root.parent / "extra.bundle"
    write(other, "outside the remote")
    git(other, "bundle", "create", str(bundle), "trunk")
    if operation == "clone":
        git(bare, "config", "uploadpack.advertiseBundleURIs", "true")
        git(bare, "config", "bundle.extra.uri", bundle.as_uri())
        git(root, "config", "--global", "transfer.bundleURI", "true")
        root = root.parent / "clone"
        git_remote.clone(str(bare), root)
        assert git(root, "config", "transfer.bundleURI") == "true"
    else:
        git(root, "config", "fetch.bundleURI", bundle.as_uri())
        with client(root) as api:
            fetch(api).raise_for_status()
        assert git(root, "config", "fetch.bundleURI") == bundle.as_uri()
    assert not git(root, "for-each-ref", "refs/bundles/")


def test_clone_refuses_git_url_rewrites_before_connecting(pair, monkeypatch):
    root, bare, _ = pair
    monkeypatch.setenv("HOME", str(root.parent))
    url = "https://example.invalid/alias"
    git(root.parent, "config", "--global", f"url.{bare}.insteadOf", url)
    target = root.parent / "redirected"
    with pytest.raises(ValueError, match="URL rewrites"):
        git_remote.clone(url, target)
    assert not target.exists()


@pytest.mark.parametrize("setting", ["rewrite", "command", "remote", "onbranch"])
def test_clone_checks_destination_config_before_connecting(pair, monkeypatch, setting):
    root, bare, other = pair
    monkeypatch.setenv("HOME", str(root.parent))
    write(other, "different")
    rules = root.parent / "destination.config"
    marker = root.parent / "ran"
    config = ("config", "--file", str(rules))
    if setting in {"rewrite", "onbranch"}:
        git(root.parent, *config, f"url.{other}.insteadOf", str(bare))
    elif setting == "remote":
        git(root.parent, *config, "remote.origin.url", str(other))
    else:
        git(root.parent, *config, "hook.notice.command", f'touch "{marker}"')
        git(root.parent, *config, "hook.notice.event", "reference-transaction")
    condition = f"gitdir:{root.parent}/**/"
    if setting == "onbranch":
        git(root.parent, "config", "--global", "init.defaultBranch", "studio-start")
        condition = "onbranch:studio-start"
    git(root.parent, "config", "--global", f"includeIf.{condition}.path", str(rules))
    assert git(root.parent, "ls-remote", "--get-url", str(bare)) == str(bare)
    target = root.parent / "clone"
    with pytest.raises(ValueError, match="hooks" if setting == "command" else "URL rewrites"):
        git_remote.clone(str(bare), target)
    assert not target.exists() and not marker.exists()


@pytest.mark.parametrize("race", ["switch", "commit"])
def test_pull_rechecks_head_after_the_last_status_read(pair, monkeypatch, race):
    root, _, other = pair
    git(root, "branch", "elsewhere")
    write(other, "upstream")
    git(other, "push")
    ready = git_remote.ready
    compared = False

    def change_after_check(workspace, revision):
        nonlocal compared
        state = ready(workspace, revision)
        if revision is None:
            compared = True
        elif compared and race == "switch":
            git(root, "switch", "-q", "elsewhere")
        elif compared:
            git(root, "commit", "-qm", "concurrent", "--allow-empty")
        return state

    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        monkeypatch.setattr(git_remote, "ready", change_after_check)
        assert transfer(api, plan).status_code == 422
        assert git(root, "rev-parse", "elsewhere") == plan["local"]
        if race == "switch":
            assert git(root, "branch", "--show-current") == "elsewhere"
            assert git(root, "rev-parse", "trunk") == plan["local"]
        else:
            assert git(root, "log", "-1", "--format=%s") == "concurrent"
        assert not (root / "upstream").exists()
        assert not git(root, "status", "--porcelain")


def test_pull_keeps_head_and_branch_locked_during_checkout(pair, monkeypatch):
    root, _, other = pair
    git(root, "branch", "elsewhere")
    write(other, "upstream")
    git(other, "push")
    attempted = False

    def during_checkout(folder, *args, **kwargs):
        nonlocal attempted
        if "merge" in args:
            with pytest.raises(ValueError):
                git(root, "symbolic-ref", "HEAD", "refs/heads/elsewhere")
            with pytest.raises(ValueError):
                git(root, "update-ref", "refs/heads/trunk", plan["local"])
            attempted = True
        return checkouts.git(folder, *args, **kwargs)

    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        monkeypatch.setattr(git_remote, "git", during_checkout)
        transfer(api, plan).raise_for_status()
        assert attempted and git(root, "rev-parse", "trunk") == plan["remote"]
        assert git(root, "rev-parse", "elsewhere") == plan["local"]


def test_pull_aborts_and_releases_locks_if_an_ignored_file_blocks_checkout(pair):
    root, _, other = pair
    write(other, "scratch")
    git(other, "push")
    (root / ".git/info").mkdir(exist_ok=True)
    (root / ".git/info/exclude").write_text("scratch\n")
    note = root / "scratch"
    note.write_text("local")
    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        assert transfer(api, plan).status_code == 422
        assert git(root, "rev-parse", "HEAD") == plan["local"]
        assert note.read_text() == "local"
        assert not git(root, "status", "--porcelain")
        note.unlink()
        transfer(api, plan).raise_for_status()
        assert note.read_text() == "example"
        assert not (root / ".git/SQUASH_MSG").exists()


@pytest.mark.parametrize("output", ["junk.log", "junk/data.log"])
def test_pull_preserves_ignored_build_outputs_created_during_checkout(pair, monkeypatch, output):
    root, _, other = pair
    write(other, output.split("/")[0])
    git(other, "push")
    (root / ".git/info").mkdir(exist_ok=True)
    (root / ".git/info/exclude").write_text("*.log\n/junk/\n")
    note = root / output

    def during_checkout(folder, *args, **kwargs):
        if "merge" in args:
            note.parent.mkdir(exist_ok=True)
            note.write_text("build output")
        return checkouts.git(folder, *args, **kwargs)

    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        monkeypatch.setattr(git_remote, "git", during_checkout)
        assert transfer(api, plan).status_code == 422
        assert git(root, "rev-parse", "trunk") == plan["local"]
        assert note.read_text() == "build output"
        assert not git(root, "status", "--porcelain")
        assert not (root / ".git/SQUASH_MSG").exists()


@pytest.mark.parametrize("reason", ["SQUASH_MSG", "reftable"])
def test_pull_refuses_unsafe_reference_updates_before_checkout(pair, reason):
    root, bare, other = pair
    if reason == "reftable":
        if git(root, "rev-parse", "--show-ref-format") == "--show-ref-format":
            pytest.skip("This Git predates reftable.")
        root = root.parent / "reftable"
        git(root.parent, "clone", "--template=", "--ref-format=reftable", str(bare), str(root))
    else:
        (root / ".git/SQUASH_MSG").write_text("prior work")
    write(other, "upstream")
    git(other, "push")
    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        result = transfer(api, plan)
        assert result.status_code == 422
        assert ("reference storage" if reason == "reftable" else reason) in result.text
        assert git(root, "rev-parse", "HEAD") == plan["local"]
        assert not (root / "upstream").exists()
        assert not git(root, "status", "--porcelain")
        if reason == "SQUASH_MSG":
            assert (root / ".git/SQUASH_MSG").read_text() == "prior work"


def test_branch_squash_configuration_cannot_stage_a_pull(pair):
    root, _, other = pair
    write(other, "upstream")
    git(other, "push")
    git(root, "config", "branch.trunk.mergeOptions", "--squash")
    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        result = transfer(api, plan)
        assert result.status_code == 422 and "merge options" in result.text
        assert not git(root, "status", "--porcelain")
        assert not (root / ".git/SQUASH_MSG").exists()


def test_repointing_remote_after_comparison_cannot_redirect_push(pair, monkeypatch):
    root, bare, _ = pair
    alternate = root.parent / "different"
    git(root, "clone", "--bare", "--no-local", str(bare), str(alternate))
    write(root, "outgoing")
    with client(root) as api:
        plan = fetch(api).raise_for_status().json()

        def repoint(folder, *args, **kwargs):
            if "push" in args:
                git(root, "remote", "set-url", "origin", str(alternate))
            return checkouts.git(folder, *args, **kwargs)

        monkeypatch.setattr(git_remote, "git", repoint)
        result = transfer(api, plan)
        assert git(root, "remote", "get-url", "origin") == str(alternate)
        assert git(alternate, "rev-parse", "trunk") == plan["remote"]
        assert git(bare, "rev-parse", "trunk") == plan["local"]
        assert result.status_code == 200


def test_never_expand_an_effective_git_url_twice(pair):
    root, bare, _ = pair
    git(root, "config", f"url.{bare}.insteadOf", "workspace-repo")
    git(root, "config", f"url.{root.parent}/elsewhere.insteadOf", str(bare))
    git(root, "remote", "set-url", "origin", "workspace-repo")
    with pytest.raises(ValueError, match="rewrite"):
        git_remote.bind(root, "origin")


@pytest.mark.parametrize("setting", ["insteadOf", "pushInsteadOf", "hook"])
def test_push_checks_the_temporary_remote_configuration(pair, setting):
    root, bare, _ = pair
    alternate = root.parent / "alternate"
    git(root, "clone", "--bare", "--no-local", str(bare), str(alternate))
    git(root, "config", f"url.{bare}.insteadOf", "studio-alias")
    git(root, "remote", "set-url", "origin", "studio-alias")
    rules = root.parent / "push.config"
    config = ("config", "--file", str(rules))
    if setting != "hook":
        git(root, *config, f"url.{alternate}.{setting}", str(bare))
    else:
        git(root, *config, "hook.notice.event", "pre-push")
        git(root, *config, "hook.notice.command", "true")
    git(root, "config", f"includeIf.hasconfig:remote.*.url:{bare}.path", str(rules))
    write(root, "outgoing")
    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        result = transfer(api, plan)
        assert result.status_code == 422
        assert ("hooks" if setting == "hook" else "URL rewrites") in result.text
        assert git(bare, "rev-parse", "trunk") == plan["remote"]
        assert git(alternate, "rev-parse", "trunk") == plan["remote"]


def test_push_does_not_apply_operator_tracking_maps_to_local_branches(pair):
    root, bare, _ = pair
    original = git(root, "rev-parse", "HEAD")
    git(root, "branch", "unrelated")
    git(root, "config", "remote.origin.fetch", "+refs/heads/trunk:refs/heads/unrelated")
    config = (root / ".git/config").read_bytes()
    write(root, "outgoing")
    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        transfer(api, plan).raise_for_status()
        assert git(bare, "rev-parse", "trunk") == plan["local"]
        assert git(root, "rev-parse", "unrelated") == original
        assert (root / ".git/config").read_bytes() == config
        assert git(root, "remote") == "origin"


def test_remote_attributes_on_unmapped_files_block_pull(pair):
    root, _, other = pair
    write(other, "unrelated", "safe fixture")
    write(other, ".gitattributes", "unrelated filter=example\n")
    git(other, "push")
    with client(root) as api:
        plan = fetch(api).raise_for_status().json()
        response = transfer(api, plan)
        assert response.status_code == 422 and "filter" in response.text
        assert git(root, "rev-parse", "HEAD") == plan["local"]
        assert not (root / "unrelated").exists()
