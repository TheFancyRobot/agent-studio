import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_studio import checkouts, git_remote, storage
from agent_studio.api import create_app
from agent_studio.workspace import Workspace, init

LIST = "/api/workspaces"
DIRECTORY = LIST + "/clone-directory"
CLONE = LIST + "/clone"
URL = "https://git.example.org/demo/juniper.git"


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    legacy = tmp_path / "local"
    init(legacy)
    with TestClient(create_app(legacy), base_url="http://127.0.0.1") as app:
        yield app


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "pizza place"
    checkouts.initialize(root)
    (root / "studio.yaml").write_text("version: 1\nproject: Pizza\nscenarios: []\n")
    return root


def test_add_from_non_git_preserves_checkout_and_defers_unlock(studio, repo, monkeypatch):
    before = studio.get("/api/project").json()
    assert not studio.get(LIST).json()
    marker = checkouts.git(repo, "status", "--porcelain")
    body = {"path": str(repo)}
    assert (
        studio.post(LIST, json=body, headers={"Origin": "https://example.org"}).status_code == 403
    )
    added = studio.post(LIST, json=body).raise_for_status().json()
    assert studio.get(LIST).json() == [{**added, "current": False, "port": None}]
    assert added["name"] == repo.name
    assert studio.post(LIST, json=body).status_code == 422
    (record,) = checkouts.workspaces()
    folder = Path(record["private"]) / ".agent-studio"
    assert not folder.exists() and not (repo / ".agent-studio").exists()
    assert checkouts.registered(added["id"]) == repo
    source = repo / "studio.yaml"
    source.rename(repo / "backup")
    with pytest.raises(ValueError, match="already exists"):
        init(repo)
    (repo / "backup").rename(source)
    with monkeypatch.context() as patch:
        patch.setattr(storage, "DEFAULT_STORE", "passphrase")
        patch.setattr(storage, "_prompt", lambda _: "short")
        with pytest.raises(ValueError):
            Workspace(repo, expected_id=added["id"])
    with pytest.raises(ValueError, match="Selected workspace changed"):
        Workspace(repo, expected_id="f" * 32)
    opened = Workspace(repo, expected_id=added["id"])
    try:
        assert opened.encrypted and opened.directory == folder
        assert not opened.history() and opened.project()["accounts"] == []
    finally:
        opened.resources.close()
    assert checkouts.git(repo, "status", "--porcelain") == marker
    assert studio.get("/api/project").json()["source"] == before["source"]
    folder.rename(folder.with_name("backup"))
    with pytest.raises(ValueError, match="Missing evidence"):
        Workspace(repo, expected_id=added["id"])


def test_retry_after_first_history_install_fails(studio, repo, monkeypatch):
    added = studio.post(LIST, json={"path": str(repo)}).raise_for_status().json()
    rename = Path.rename

    def interrupted(path, destination):
        if path.name == storage.STAGING:
            raise OSError("interrupted installation")
        return rename(path, destination)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", interrupted)
        with pytest.raises(OSError, match="interrupted installation"):
            Workspace(repo, expected_id=added["id"])
    opened = Workspace(repo, expected_id=added["id"])
    try:
        assert opened.encrypted and not (opened.directory.parent / "unopened").exists()
    finally:
        opened.resources.close()


def test_mapping_requires_current_preview_and_explicit_save(studio, repo):
    (repo / "studio.yaml").unlink()
    body = {"path": str(repo)}
    proposal = studio.post(LIST, json=body).raise_for_status().json()
    config = repo / "studio.config.yml"
    assert not config.exists() and not checkouts.workspaces()
    (repo / "resources/dev/assistants").mkdir(parents=True)
    body["mapping_revision"] = proposal["mapping_revision"]
    assert studio.post(LIST, json=body).status_code == 422
    assert not config.exists() and not checkouts.workspaces()
    proposal = studio.post(LIST, json={"path": str(repo)}).json()
    assert "vapi" in proposal["config"]
    body["mapping_revision"] = proposal["mapping_revision"]
    added = studio.post(LIST, json=body).raise_for_status().json()
    assert checkouts.registered(added["id"]) == repo
    assert config.read_text() == proposal["config"]
    with storage.storage(repo) as (_, encrypted):
        assert encrypted


def test_rejects_bad_paths_definitions_and_tracked_history(studio, repo):
    (repo / "nested").mkdir()
    for path in (repo.parent, repo / "nested", repo / "missing", ".", "file:///tmp/checkout"):
        assert studio.post(LIST, json={"path": str(path)}).status_code == 422
    definition = repo / "studio.yaml"
    definition.write_text("version: 9\n")
    assert studio.post(LIST, json={"path": str(repo)}).status_code == 422
    definition.unlink()
    definition.symlink_to(repo.parent / "local" / "studio.yaml")
    assert studio.post(LIST, json={"path": str(repo)}).status_code == 422
    definition.unlink()
    (repo / ".agent-studio").mkdir()
    (repo / ".agent-studio" / "history").touch()
    checkouts.git(repo, "add", "-f", ".agent-studio")
    assert "tracked" in studio.post(LIST, json={"path": str(repo)}).text
    assert not checkouts.workspaces()


def test_operator_yaml_overrides_saved_directory_even_in_a_stale_tab(studio, repo, tmp_path):
    default = studio.get(DIRECTORY).raise_for_status().json()
    assert default["source"] == "default"
    body = {"directory": str(tmp_path / "downloads"), "revision": default["revision"]}
    saved = studio.put(DIRECTORY, json=body).raise_for_status().json()
    assert saved["source"] == "web" and saved["directory"] == body["directory"]
    assert studio.put(DIRECTORY, json=body).status_code == 422
    (repo / "settings.yaml").write_text("clone_directory: /tmp/ignored")
    assert studio.get(DIRECTORY).json() == saved
    yaml = Path(saved["yaml"])
    yaml.write_text(f"clone_directory: {tmp_path}/managed\n")
    managed = studio.get(DIRECTORY).raise_for_status().json()
    assert managed["source"] == "yaml" and managed["directory"] == str(tmp_path / "managed")
    body["revision"] = managed["revision"]
    assert studio.put(DIRECTORY, json=body).status_code == 422
    assert studio.post(CLONE, json={"url": URL, "revision": saved["revision"]}).status_code == 422
    assert not (tmp_path / "downloads").exists()
    for bad in (
        "clone_directory: relative",
        "clone_directory: /\nclone_directory: /tmp",
        "wrong: /tmp",
    ):
        yaml.write_text(bad)
        assert studio.get(DIRECTORY).status_code == 422
        assert (
            studio.post(CLONE, json={"url": URL, "revision": saved["revision"]}).status_code == 422
        )
    yaml.unlink()
    assert studio.get(DIRECTORY).json() == saved
    for path in (repo / "deep", tmp_path / "private/agent-studio/workspaces", Path("relative")):
        assert (
            studio.put(
                DIRECTORY, json={"directory": str(path), "revision": saved["revision"]}
            ).status_code
            == 422
        )


@pytest.mark.parametrize(
    ("remote", "branch"),
    [
        (URL, "main"),
        ("build-bot@git.example.org:team/juniper.git", "main"),
        ("ssh://build-bot@git.example.org:2222/juniper", "main"),
        (URL, "missing"),
        (URL, "empty"),
        (URL, "filtered"),
        (URL, "private"),
    ],
)
def test_clone_real_checkout_without_network(studio, repo, tmp_path, monkeypatch, remote, branch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    (tmp_path / ".gitconfig").write_text(
        '[credential "https://git.example.org"]\n'
        "    helper = fixture\n    useHttpPath = true\n    username = test\n"
        '[url "https://unrelated.example.org/"]\n    insteadOf = https://git.example.org/\n'
    )
    if branch == "filtered":
        (repo / ".gitattributes").write_text("*.yaml filter=operator\n")
        checkouts.git(repo, "add", ".gitattributes")
    if branch == "private":
        (repo / ".agent-studio").mkdir()
        (repo / ".agent-studio/fixture").write_text("test")
        checkouts.git(repo, "add", "-f", ".agent-studio/fixture")
    if branch != "empty":
        checkouts.git(repo, "add", "studio.yaml")
        checkouts.git(
            repo,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "Demo",
        )
    if branch == "missing":
        checkouts.git(repo, "symbolic-ref", "HEAD", "refs/heads/missing-default")
    original = subprocess.check_output

    def offline(args, **kwargs):
        if "clone" in args:
            assert args[-3:-1] == ["--", remote]
            assert {"--no-recurse-submodules", "--template=", "--no-checkout"} <= set(args)
            assert {
                "http.followRedirects=false",
                "transfer.bundleURI=false",
                "fetch.bundleURI=",
            } <= set(args)
            env = kwargs["env"]
            assert env["GIT_ALLOW_PROTOCOL"] == ("https" if remote == URL else "ssh")
            assert env["GIT_TERMINAL_PROMPT"] == "0" and env["GIT_CONFIG_GLOBAL"] == os.devnull
            assert "STUDIO_KEY_FILE" not in env
            if remote == URL:
                keys = [env[f"GIT_CONFIG_KEY_{i}"] for i in range(int(env["GIT_CONFIG_COUNT"]))]
                assert "credential.https://git.example.org.helper" in keys
                assert keys[0] == f"http.{remote}.followRedirects"
                assert env["GIT_CONFIG_VALUE_0"] == "false"
                assert all(key.startswith("credential.") for key in keys[1:])
            else:
                assert "BatchMode=yes" in env["GIT_SSH_COMMAND"]
            # Replace only the transport. Exercise Git, staging, installation and registration.
            env["GIT_ALLOW_PROTOCOL"] = "file"
            args[-2] = repo.as_uri()
        return original(args, **kwargs)

    monkeypatch.setattr(subprocess, "check_output", offline)
    location = studio.get(DIRECTORY).json()
    Path(location["yaml"]).write_text(f"clone_directory: {tmp_path}/Pizza projects\n")
    location = studio.get(DIRECTORY).json()
    body = {"url": remote, "revision": location["revision"]}
    destination = tmp_path / "Pizza projects" / "juniper"
    response = studio.post(CLONE, json=body)
    errors = {
        "missing": "Default branch unavailable",
        "filtered": "filters",
        "private": "private evidence",
    }
    if branch in errors:
        assert response.status_code == 422 and errors[branch] in response.text
        assert not destination.exists()
        assert not list(destination.parent.iterdir()) and not checkouts.workspaces()
        return
    clone = response.raise_for_status().json()
    assert clone["path"] == str(destination)
    if branch == "empty":
        assert "mapping_revision" in studio.post(LIST, json=clone).raise_for_status().json()
        return
    assert (destination / "studio.yaml").read_bytes() == (repo / "studio.yaml").read_bytes()
    assert checkouts.git(destination, "status", "--porcelain") == b""
    assert studio.post(CLONE, json=body).status_code == 422
    added = studio.post(LIST, json=clone).raise_for_status().json()
    assert checkouts.registered(added["id"]) == destination


def test_git_matches_scoped_helpers_in_order_without_unrelated_config(tmp_path, monkeypatch):
    # No host configuration or real account. These helpers only answer a fictional request.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    checkouts._prepare()
    env = {
        "HOME": str(tmp_path),
        "PATH": os.environ["PATH"],
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    (tmp_path / ".gitconfig").write_text(
        '[credential]\n    helper = "!sh ~/stop"\n'
        '[credential "https://git.example.org"]\n'
        "    helper =\n    username = operator\n    useHttpPath = true\n"
        '    helper = "!sh ~/first"\n    helper = "!sh ~/second"\n'
        '[credential "https://other.example.org"]\n    helper = "!sh ~/stop"\n'
        '[url "https://other.example.org/"]\n    insteadOf = https://git.example.org/\n'
    )
    (tmp_path / "stop").write_text("echo quit=true\n")
    (tmp_path / "first").write_text('cat > "$HOME/request"\n')
    (tmp_path / "second").write_text(
        'grep -qx username=operator "$HOME/request" && '
        'grep -qx path=demo/juniper.git "$HOME/request" && echo password=fictional\n'
    )
    checkouts._credential_config(env)
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    reply = subprocess.run(
        ["git", "credential", "fill"],
        input=f"url={URL}\n\n",
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    assert "password=fictional" in reply.stdout


def test_yaml_change_during_a_clone_requires_reconfirmation(studio, monkeypatch, tmp_path):
    current = studio.get(DIRECTORY).json()
    managed = tmp_path / "managed"

    def checkout(root, *args, **kwargs):
        if "clone" in args:
            Path(args[-1]).mkdir()
            Path(current["yaml"]).write_text(f"clone_directory: {managed}\n")
        return b""

    monkeypatch.setattr(git_remote, "git", checkout)
    response = studio.post(CLONE, json={"url": URL, "revision": current["revision"]})
    assert response.status_code == 422 and "Clone directory changed" in response.text
    assert not list(Path(current["directory"]).iterdir())
    assert not managed.exists() and not checkouts.workspaces()


def test_failed_clone_install_releases_only_its_empty_directory(studio, monkeypatch):
    current = studio.get(DIRECTORY).json()
    parent = Path(current["directory"])
    target = parent / "juniper"
    body = {"url": URL, "revision": current["revision"]}

    def checkout(root, *args, **kwargs):
        if "clone" in args:
            Path(args[-1]).mkdir()
        return b""

    def fail(path, destination):
        raise PermissionError("failed to install")

    monkeypatch.setattr(git_remote, "git", checkout)
    monkeypatch.setattr(Path, "rename", fail)
    assert studio.post(CLONE, json=body).status_code == 422
    assert not list(parent.iterdir())
    target.mkdir()
    assert studio.post(CLONE, json=body).status_code == 422
    assert target.is_dir()


def test_clone_rejects_unsafe_urls_and_cleans_up_failures(studio, monkeypatch):
    current = studio.get(DIRECTORY).json()
    destination = Path(current["directory"])

    def fail(*args, **kwargs):
        assert "clone" in args
        Path(args[-1]).mkdir()
        raise OSError("internal path")

    monkeypatch.setattr(git_remote, "git", fail)
    for url in (
        "file:///repo",
        "/repo",
        "--upload-pack=bad",
        "http://host/repo",
        "https://user:hidden@host/repo",
        "ssh://git:hidden@host/repo",
        "https://host/../repo",
        "https://host/.git",
        URL + "?token=hidden",
    ):
        failure = studio.post(CLONE, json={"url": url, "revision": current["revision"]})
        assert failure.status_code == 422 and "hidden" not in failure.text
    assert not destination.exists()
    failure = studio.post(CLONE, json={"url": URL, "revision": current["revision"]})
    assert failure.status_code == 422 and "internal path" not in failure.text
    assert not list(destination.iterdir())


def test_web_clone_explains_git_access_without_returning_git_output(studio, monkeypatch):
    current = studio.get(DIRECTORY).json()

    def failed_clone(args, **kwargs):
        assert "clone" in args
        raise subprocess.CalledProcessError(128, args, stderr=b"private detail")

    monkeypatch.setattr(subprocess, "check_output", failed_clone)
    response = studio.post(CLONE, json={"url": URL, "revision": current["revision"]})
    assert response.status_code == 422
    assert "credential helper" in response.text and "SSH" in response.text
    assert "private detail" not in response.text and URL not in response.text
    assert not list(Path(current["directory"]).iterdir())
