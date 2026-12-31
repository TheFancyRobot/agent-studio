"""One operator-selected Git remote. Only exchange the current branch."""

import os
import re
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from .checkouts import git, repository
from .git_actions import (
    NO_HOOKS,
    CommitTree,
    check_configured_hooks,
    check_filters,
    check_hooks,
    ready,
    ref_transaction,
    supported_branch,
    validate_target,
    verify_checkout,
)
from .schema import Schema, digest
from .workspace_git import STALE, checkout, status
from .worktree import path_key

SSH_USER = r"[\w.][\w.-]*"


class Fetch(Schema):
    revision: str


class Transfer(Fetch):
    action: Literal["pull", "push"]
    preview_revision: str


def protocol(url):
    invalid = "Use an absolute path or a credential-free HTTPS or SSH Git URL."
    if not url or not url.isprintable() or len(url) > 2048:
        raise ValueError(invalid)
    if Path(url).is_absolute():
        return "file"
    if any(c.isspace() or c in "?#\\" for c in url):
        raise ValueError(invalid)
    if re.fullmatch(rf"(?:{SSH_USER}@)?[\w][\w.-]*:[\w./~-]+", url) and "://" not in url:
        return "ssh"
    try:
        parts = urlsplit(url)
        if (
            parts.scheme in ("ssh", "https")
            and parts.hostname
            and parts.path
            and not parts.hostname.startswith("-")
            and parts.password is None
            and (
                parts.username is None
                or parts.scheme == "ssh"
                and re.fullmatch(SSH_USER, parts.username)
            )
            and parts.port != 0
        ):
            return parts.scheme
    except ValueError:
        pass
    raise ValueError(invalid)


def _transport(url):
    return protocol(url), url


def clone(url, destination, branch=None, *, confirm_web_destination=None):
    # Browser clones use only the selected transport and the machine’s credential helpers.
    isolated = confirm_web_destination is not None
    transport = _transport(url)
    destination = destination.absolute()
    parent = destination.parent.resolve(strict=True)
    if os.path.lexists(destination) or repository(parent):
        raise ValueError("Choose a new directory outside any Git checkout.")
    args = []
    if branch is not None:
        if not supported_branch(branch):
            raise ValueError("Specify a valid Git branch.")
        git(parent, "check-ref-format", "refs/heads/" + branch)
        args = ["--branch", branch]
    with TemporaryDirectory(dir=parent) as folder:
        root = Path(folder) / "checkout"
        init_config = ()
        if not isolated:
            # Probe the same path and initial branch without running configured init hooks.
            initial = git(parent, "var", "GIT_DEFAULT_BRANCH").removesuffix(b"\n")
            init_config = ("-c", "init.defaultBranch=" + os.fsdecode(initial))
            git(parent, *init_config, "init", "--quiet", "--template=", str(root), isolated=True)
            git(root, "config", "--local", "remote.origin.url", url)
            check_configured_hooks(
                root, "reference-transaction", "post-index-change", "post-checkout"
            )
            if git(root, "remote", "get-url", "--all", "origin") != os.fsencode(url) + b"\n":
                raise ValueError("Use the full clone URL without Git URL rewrites.")
            root.rename(Path(folder) / "probe")
        git(
            parent,
            *init_config,
            *NO_HOOKS,
            "clone",
            "--origin",
            "origin",
            "--no-local",
            "--no-checkout",
            "--template=",
            "--no-recurse-submodules",
            *args,
            "--",
            url,
            str(root),
            isolated=isolated,
            transport=transport,
        )
        head = (
            git(root, "symbolic-ref", "HEAD", isolated=isolated)
            .decode()
            .strip()
            .removeprefix("refs/heads/")
        )
        if git(root, "for-each-ref", "--count=1", "refs/heads/", isolated=isolated):
            tree = CommitTree(root, "HEAD", isolated=isolated)
            if not isolated:
                check_hooks(root, "post-index-change")
            check_filters(root, "HEAD", tree.entries, isolated=isolated)
            git(root, *NO_HOOKS, "read-tree", "-m", "-u", "HEAD", isolated=isolated)
        elif git(root, "for-each-ref", "--count=1", "refs/remotes/", isolated=isolated):
            if isolated:
                raise ValueError(
                    "Default branch unavailable. Fix it or clone a branch in your Git client "
                    "and add the local repository."
                )
            raise ValueError("The default branch is unavailable. Specify --branch.")
        if isolated:
            confirm_web_destination()
        root.chmod(0o700)
        destination.mkdir(mode=0o700)
        reserved = destination.lstat()
        try:
            root.rename(destination)
        except OSError:
            # Release only our own still-empty reservation so a retry can succeed.
            with suppress(OSError):
                if os.path.samestat(reserved, destination.lstat()):
                    destination.rmdir()
            raise
    return {"checkout": str(destination), "branch": head}


def bind(root, name):
    if name is None:
        return None
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}", name):
        raise ValueError("Specify a simple configured Git remote name.")
    git(root, "check-ref-format", f"refs/remotes/{name}/branch")
    fetch = git(root, "remote", "get-url", "--all", name)
    push = git(root, "remote", "get-url", "--push", "--all", name)
    if (
        fetch != push
        or fetch.count(b"\n") != 1
        or git(root, "config", "--bool", "--default", "false", f"remote.{name}.mirror").strip()
        == b"true"
    ):
        raise ValueError("Select one non-mirror remote with a single shared fetch and push URL.")
    url = fetch.removesuffix(b"\n").decode()
    protocol(url)
    # Applying the reviewed URL a second time must not redirect the transfer.
    if git(root, "ls-remote", "--get-url", "--", url) != fetch:
        raise ValueError("Use a Git URL without further fetch rewrites.")
    for key in git(root, "config", "--name-only", "--list", "-z").split(b"\0"):
        if key.startswith(b"url.") and key.endswith(b".pushinsteadof"):
            prefixes = git(root, "config", "-z", "--get-all", os.fsdecode(key)).split(b"\0")[:-1]
            if any(fetch.startswith(prefix) for prefix in prefixes):
                raise ValueError("Use a Git URL without further push rewrites.")
    return {"name": name, "url": url}


def _tip(root, remote, ref):
    if bind(root, remote["name"]) != remote:
        raise ValueError("Remote settings changed. Check the URL and reopen this checkout.")
    output = git(
        root,
        "ls-remote",
        "--heads",
        "--refs",
        "--",
        remote["url"],
        ref,
        transport=_transport(remote["url"]),
    )
    for line in output.split(b"\n"):
        oid, _, branch = line.partition(b"\t")
        if branch == ref.encode() and re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", oid):
            return oid.decode()
    if output:
        raise ValueError("Unexpected Git response. Inspect the remote in your Git client.")
    return None


def _changes(root, revs):
    # Check the complete outgoing history, including files removed in a later commit.
    raw = git(
        root, "log", "--format=", "--name-only", "--no-renames", "-m", "--root", "-z", revs, "--"
    )
    if len(raw) > 8_000_000:
        raise ValueError("Review this large transfer in your Git client.")
    paths = sorted({os.fsdecode(p) for p in raw.split(b"\0") if p})
    for path in paths:
        if not path.isprintable() or any(
            part in (".agent-studio", ".agent-studio-staging", ".env")
            or part.startswith(".env.")
            and part != ".env.example"
            or part.endswith((".key", ".pem", ".pfx", ".p12"))
            for part in map(path_key, Path(path).parts)
        ):
            raise ValueError(
                "History contains private or unsupported paths. Inspect it in your Git client."
            )
    if len(paths) > 500:
        raise ValueError("Review more than 500 changed paths in your Git client.")
    return paths


def _compare(root, remote, local, branch):
    ref = "refs/heads/" + branch
    tracking = "refs/remotes/" + remote["name"] + "/" + branch
    # for-each-ref omits dangling aliases, which fetch would follow into a different branch.
    if branch == "HEAD" or git(
        root, "symbolic-ref", "--quiet", "--no-recurse", tracking, missing_ok=True
    ):
        raise ValueError("Use a regular remote branch.")
    if (
        git(root, "rev-parse", "--is-shallow-repository").strip() == b"true"
        or git(root, "for-each-ref", "--count=1", "refs/replace/")
        or (
            root / os.fsdecode(git(root, "rev-parse", "--git-path", "info/grafts").rstrip(b"\n"))
        ).exists()
    ):
        raise ValueError("Use a complete Git history without grafts or replacement objects.")
    tip = _tip(root, remote, ref)
    if tip:
        git(
            root,
            "fetch",
            "--no-tags",
            "--no-prune",
            "--no-recurse-submodules",
            "--no-write-fetch-head",
            "--refmap=",
            "--",
            remote["url"],
            ref + ":" + tracking,
            transport=_transport(remote["url"]),
        )
        if git(root, "rev-parse", "--verify", tracking).strip() != tip.encode():
            raise ValueError(STALE)
        ahead, behind = map(
            int, git(root, "rev-list", "--left-right", "--count", local + "..." + tip, "--").split()
        )
    else:
        ahead, behind = int(git(root, "rev-list", "--count", local, "--")), 0
    action = None
    paths = []
    if ahead and not behind:
        action = "push"
        paths = _changes(root, tip + ".." + local if tip else local)
    if behind and not ahead:
        action = "pull"
        paths = _changes(root, local + ".." + tip)
    return {
        "local": local,
        "remote": tip,
        "ahead": ahead,
        "behind": behind,
        "action": action,
        "paths": paths,
    }


def _checkout_pull(root, tip):
    # --squash leaves HEAD to the prepared transaction. Unlike read-tree, merge can
    # protect ignored files at checkout time. The branch still advances to the exact tip.
    message = root / os.fsdecode(git(root, "rev-parse", "--git-path", "SQUASH_MSG").rstrip(b"\n"))
    try:
        with message.open("xb") as reserved:
            try:
                git(
                    root,
                    "-c",
                    "submodule.recurse=false",
                    *NO_HOOKS,
                    "-c",
                    "hook.post-merge.enabled=false",
                    "merge",
                    "--ff-only",
                    "--squash",
                    "--no-autostash",
                    "--no-overwrite-ignore",
                    "--no-edit",
                    "--no-stat",
                    tip,
                )
            finally:
                if os.path.samestat(os.fstat(reserved.fileno()), message.lstat()):
                    message.unlink()
    except OSError:
        raise ValueError(
            "Check SQUASH_MSG and finish any pending squash in your Git client."
        ) from None


def exchange(workspace, remote, body):
    if not remote:
        raise ValueError("Reopen the checkout with --git-remote NAME to enable transfers.")
    root = checkout(workspace)
    state = ready(workspace, body.revision)
    branch, local = state["branch"], state["commit"]
    if not local or not supported_branch(branch):
        raise ValueError("Choose a local branch with a commit.")
    check_hooks(root, "reference-transaction", "post-fetch", "pre-auto-gc")
    result = _compare(root, remote, local, branch)
    # Fetch may legitimately change the upstream counts in status.
    latest = ready(workspace, None)
    if (
        latest["branch"] != branch
        or latest["commit"] != local
        or bind(root, remote["name"]) != remote
    ):
        raise ValueError(STALE)
    token = digest([workspace.preview_session, remote, branch, result])
    if not isinstance(body, Transfer):
        return {**result, "revision": latest["revision"], "preview_revision": token}
    if result["action"] != body.action or body.preview_revision != token:
        raise ValueError(STALE)
    ref = "refs/heads/" + branch
    tip = result["remote"]
    if body.action == "pull":
        if latest["files"] or latest["hidden"]:
            raise ValueError("Commit or move pending changes before pulling.")
        check_hooks(root, "post-merge", "pre-merge-commit", "post-index-change")
        if git(root, "config", "--default", "", "--get", f"branch.{branch}.mergeOptions").strip():
            raise ValueError("Use your Git client for a branch with custom merge options.")
        check_filters(root, local, result["paths"])
        ready(workspace, latest["revision"])
        # An update through HEAD locks both HEAD and its referent at the reviewed commit.
        with ref_transaction(root, f"update HEAD {tip} {local}"):
            if (
                git(root, "symbolic-ref", "--no-recurse", "HEAD").strip() != ref.encode()
                or git(root, "symbolic-ref", "--quiet", ref, missing_ok=True)
                or status(workspace)["revision"] != latest["revision"]
            ):
                raise ValueError(STALE)
            validate_target(root, tip)
            _checkout_pull(root, tip)
        verify_checkout(workspace, branch, tip)
        return {"commit": tip}
    # The explicit lease checks the reviewed tip atomically, including an absent branch.
    # Only an ancestor proved by the fresh comparison above may be advanced.
    if tip:
        git(root, "merge-base", "--is-ancestor", tip, local)
    # Git 2.56 can look up fetch mappings even for URL pushes. Use a one-command
    # remote with the reviewed URL and no fetch mapping or persistent config.
    destination = "studio-" + uuid4().hex
    config = ("-c", f"remote.{destination}.url={remote['url']}")
    transport = _transport(remote["url"])
    # Adding a URL can activate conditional settings, including hooks and URL rewrites.
    check_hooks(root, "pre-push", "reference-transaction", config=config)
    # remote get-url ignores command-line-only remotes on supported Git versions.
    routes = git(root, *config, "remote", "-v", transport=transport).split(b"\n")
    prefix = destination.encode() + b"\t"
    expected = prefix + os.fsencode(remote["url"])
    if [line for line in routes if line.startswith(prefix)] != [
        expected + b" (fetch)",
        expected + b" (push)",
    ]:
        raise ValueError("Use a single push URL without further Git URL rewrites.")
    git(
        root,
        *config,
        "push",
        "--no-follow-tags",
        "--recurse-submodules=no",
        "--force-with-lease=" + ref + ":" + (tip or ""),
        "--",
        destination,
        local + ":" + ref,
        transport=transport,
    )
    return {"commit": local}
