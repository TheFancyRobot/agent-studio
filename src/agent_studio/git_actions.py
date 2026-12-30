"""Operator-initiated local Git actions. Never stage an entire checkout."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field

from .checkouts import git
from .definitions import Definitions
from .layouts import CONFIG, SINGLE
from .schema import Schema, Text, digest, parse
from .workspace_git import STALE, _blob, checkout, patch, reviewed_file, status
from .worktree import Tree, path_key, private, relative


class FileAction(Schema):
    action: Literal["stage", "unstage"]
    path: str
    revision: str
    file_revision: str


class Commit(Schema):
    paths: list[str] = Field(min_length=1, max_length=100)
    message: Text
    revision: str


class CreateCommit(Commit):
    preview_revision: str


class Branch(Schema):
    name: str = Field(min_length=1, max_length=240)
    revision: str
    target: str | None = None


def ready(workspace, revision):
    state = status(workspace)
    if revision is not None and revision != state["revision"]:
        raise ValueError(STALE)
    if workspace.jobs:
        raise ValueError("Finish active runs before changing Git.")
    folder = Path(
        os.fsdecode(git(workspace.path.parent, "rev-parse", "--absolute-git-dir").rstrip(b"\n"))
    )
    if state["conflicts"] or any(
        (folder / name).exists()
        for name in (
            "MERGE_HEAD",
            "CHERRY_PICK_HEAD",
            "REVERT_HEAD",
            "rebase-merge",
            "rebase-apply",
            "sequencer",
            "BISECT_START",
            "index.lock",
        )
    ):
        raise ValueError("Finish the current Git operation in your Git client and refresh.")
    return state


def check_hooks(root, *hooks):
    directory = root / os.fsdecode(git(root, "rev-parse", "--git-path", "hooks").rstrip(b"\n"))
    if any(os.access(directory / name, os.X_OK) for name in hooks):
        raise ValueError("This checkout has active Git hooks. Use your Git client.")


def _entry(root, path, mode, oid, *, index=None):
    if oid:
        git(root, "update-index", "--add", "--cacheinfo", f"{mode},{oid},{path}", index=index)
    else:
        git(root, "--literal-pathspecs", "update-index", "--force-remove", "--", path, index=index)


def stage(workspace, body):
    root = checkout(workspace)
    review, row, current, mode = reviewed_file(workspace, body.path, body.revision)
    if review["file_revision"] != body.file_revision:
        raise ValueError(STALE)
    if body.action == "stage" and row["unstaged"]:
        # Hash the exact reviewed bytes, never a path that could now be a directory.
        oid = (
            None
            if current is None
            else git(
                root, "hash-object", "-w", "--path=" + body.path, "--stdin", data=current.encode()
            )
            .decode()
            .strip()
        )
    elif body.action == "unstage" and row["staged"]:
        mode, oid = row["modes"][0], row["head"]
    else:
        raise ValueError(STALE)
    ready(workspace, body.revision)
    check_hooks(root, "post-index-change")
    _entry(root, body.path, mode, oid)
    return {"path": body.path}


def commit(workspace, body):
    # A later working edit does not invalidate a preview of a staged blob.
    creating = isinstance(body, CreateCommit)
    state = ready(workspace, None if creating else body.revision)
    root = workspace.path.parent
    if not state["branch"]:
        raise ValueError("Create a branch before committing.")
    if "\0" in body.message or len(set(body.paths)) != len(body.paths):
        raise ValueError("Check the commit message and select each file once.")
    staged = {f["path"]: f for f in state["files"] if f["staged"]}
    previews = []
    size = 0
    for path in body.paths:
        if path not in staged:
            raise ValueError(STALE)
        row = staged[path]
        try:
            diff = patch(path, _blob(root, row["head"]), _blob(root, row["index"]))
        except UnicodeError:
            raise ValueError("Review binary files in your Git client.") from None
        size += len(diff)
        if size > 2_048_000:
            raise ValueError("Review fewer files at a time.")
        previews.append({"path": path, "diff": diff, "modes": row["modes"][:2]})
    token = digest(
        [
            workspace.preview_session,
            state["commit"],
            state["branch"],
            body.revision,
            body.message,
            previews,
            [staged[path]["index"] for path in body.paths],
        ]
    )
    if not creating:
        return {"files": previews, "preview_revision": token}
    if token != body.preview_revision:
        raise ValueError(STALE)
    check_hooks(
        root,
        "pre-commit",
        "prepare-commit-msg",
        "commit-msg",
        "post-commit",
        "post-index-change",
        "reference-transaction",
    )
    # Commit from a private index so other staged files and later edits remain intact.
    with TemporaryDirectory() as folder:
        index = Path(folder) / "index"
        git(root, "read-tree", state["commit"] or "--empty", index=index)
        for path in sorted(body.paths, key=lambda item: staged[item]["index"] is not None):
            row = staged[path]
            _entry(root, path, row["modes"][1], row["index"], index=index)
        ready(workspace, state["revision"])
        try:
            git(
                root,
                "commit",
                "--quiet",
                "--cleanup=verbatim",
                "-F",
                "-",
                index=index,
                data=(body.message + "\n").encode(),
            )
        except ValueError:
            raise ValueError(
                "Check Git author settings, signing, the index and git log before retrying."
            ) from None
    return {"commit": git(root, "rev-parse", "HEAD").decode().strip()}


class CommitTree(Tree):
    """Read definitions directly from a commit, without checking it out or running filters."""

    def __init__(self, root, oid):
        self.root = root
        self.entries = {}
        self.children = {}
        raw = git(root, "ls-tree", "-rz", "-t", oid)
        if len(raw) > 16_000_000 or raw.count(b"\0") > 100_000:
            raise ValueError("Verify this large checkout in your Git client.")
        for record in raw.split(b"\0"):
            if not record:
                continue
            fields, name = record.split(b"\t", 1)
            path = Path(os.fsdecode(name))
            if path_key(path.parts[0]) in (".agent-studio", ".agent-studio-staging"):
                raise ValueError("Refusing a branch with tracked private evidence.")
            mode, _, blob = fields.decode().split()
            self.entries[path] = (mode, blob)
            if not private(path.name):
                self.children.setdefault(path.parent, []).append(path.name)

    def names(self, path):
        return sorted(self.children.get(path, []))

    def kind(self, path):
        if not path.parts:
            return "dir"
        relative(str(path))
        if path not in self.entries:
            return None
        mode = self.entries[path][0]
        if mode == "040000":
            return "dir"
        if mode in ("100644", "100755"):
            return "file"
        raise ValueError("Use a branch with regular, unlinked definitions.")

    def read(self, path, *, optional=False, limit=256000):
        kind = self.kind(path)
        if optional and kind is None:
            return None
        if kind != "file":
            raise ValueError("The branch needs a Studio project before switching.")
        value = _blob(self.root, self.entries[path][1])
        if len(value) > limit:
            raise ValueError("The project on that branch exceeds the file limit.")
        return value


def validate_target(root, oid):
    tree = CommitTree(root, oid)
    mapping = tree.read(CONFIG, optional=True)
    parse(Definitions(tree, mapping).source if mapping is not None else tree.read(SINGLE))


def branches(workspace):
    raw = git(
        checkout(workspace),
        "for-each-ref",
        "--format=%(refname:strip=2) %(objectname)",
        "refs/heads/",
    )
    return dict(line.split(" ", 1) for line in raw.decode().splitlines())


def switch(workspace, body):
    state = ready(workspace, body.revision)
    root = workspace.path.parent
    name = body.name
    if not state["commit"]:
        raise ValueError("Make a first commit before working on a branch.")
    if name.startswith("-") or name in ("HEAD", "@") or not name.isprintable():
        raise ValueError("Choose a valid local branch name.")
    git(root, "check-ref-format", "refs/heads/" + name)
    check_hooks(root, "post-checkout", "post-index-change", "reference-transaction")
    if body.target is None:
        git(root, "switch", "--no-recurse-submodules", "-c", name)
    else:
        if state["files"] or state["hidden"]:
            raise ValueError("Commit or move pending changes before switching branches.")
        if branches(workspace).get(name) != body.target:
            raise ValueError(STALE)
        validate_target(root, body.target)
        ready(workspace, body.revision)
        if branches(workspace).get(name) != body.target:
            raise ValueError(STALE)
        git(
            root,
            "switch",
            "--no-overwrite-ignore",
            "--no-guess",
            "--no-recurse-submodules",
            "--",
            name,
        )
    return {"branch": name}
