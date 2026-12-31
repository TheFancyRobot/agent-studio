"""Operator-initiated local Git actions. Never stage an entire checkout."""

import os
import select
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field

from .checkouts import git, git_environment
from .definitions import Definitions, read_checkout
from .layouts import CONFIG, SINGLE
from .schema import Schema, digest, parse
from .workspace_git import STALE, _blob, checkout, patch, reviewed_file, status
from .worktree import Tree, path_key, private, relative

# The incoming tree may add hooks to a worktree-relative core.hooksPath after preflight.
NO_HOOKS = (
    "-c",
    f"core.hooksPath={os.devnull}",
    "-c",
    "hook.post-checkout.enabled=false",
    "-c",
    "hook.post-index-change.enabled=false",
    "-c",
    "hook.reference-transaction.enabled=false",
)


class FileAction(Schema):
    action: Literal["stage", "unstage"]
    path: str
    revision: str
    file_revision: str


class Commit(Schema):
    paths: list[str] = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=8000)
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
            "HEAD.lock",
        )
    ):
        raise ValueError("Finish the current Git operation in your Git client and refresh.")
    return state


def check_configured_hooks(root, *hooks, config=()):
    # Git 2.54 supports hook commands but not the event-wide disable switch.
    events = {name.encode() for name in hooks}
    for key in set(git(root, *config, "config", "--name-only", "--list", "-z").split(b"\0")):
        if key.startswith(b"hook.") and key.endswith(b".event"):
            configured = git(root, *config, "config", "-z", "--get-all", os.fsdecode(key))
            if events.intersection(configured.split(b"\0")):
                raise ValueError("Use your Git client for configured Git hooks.")


def check_hooks(root, *hooks, config=()):
    check_configured_hooks(root, *hooks, config=config)
    directory = root / os.fsdecode(
        git(root, *config, "rev-parse", "--git-path", "hooks").rstrip(b"\n")
    )
    if any(os.access(directory / name, os.X_OK) for name in hooks):
        raise ValueError("This checkout has active Git hooks. Use your Git client.")


def _entry(root, path, mode, oid, *, index=None):
    if oid:
        git(root, "update-index", "--add", "--cacheinfo", f"{mode},{oid},{path}", index=index)
    else:
        git(root, "--literal-pathspecs", "update-index", "--force-remove", "--", path, index=index)


def _stage_blob(root, path, folder):
    # Git add consults the indexed file and missing .gitattributes. Hash-object ignores them.
    attrs = [str(parent / ".gitattributes") for parent in Path(path).parents]
    entries = git(root, "--literal-pathspecs", "ls-files", "--stage", "-z", "--", path, *attrs)
    index = Path(folder) / ".index"
    git(root, *NO_HOOKS, "update-index", "-z", "--index-info", data=entries, index=index)
    # Only the real checkout knows which local ignore exceptions made this path visible.
    git(
        root,
        *NO_HOOKS,
        "--work-tree=" + folder,
        "--literal-pathspecs",
        "add",
        "--force",
        "--",
        path,
        index=index,
    )
    return git(root, "rev-parse", "--verify", ":0:" + path, index=index).decode().strip()


def stage(workspace, body):
    root = checkout(workspace)
    check_hooks(root, "post-index-change")
    with TemporaryDirectory() as folder:
        review, row, current, mode = reviewed_file(workspace, body.path, body.revision, folder)
        if review["file_revision"] != body.file_revision:
            raise ValueError(STALE)
        if body.action == "stage" and row["unstaged"]:
            oid = None if current is None else _stage_blob(root, body.path, folder)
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
    if not body.message.strip() or "\0" in body.message or len(set(body.paths)) != len(body.paths):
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
        tree = git(root, "write-tree", index=index).decode().strip()
    parent = state["commit"]
    ref = "refs/heads/" + state["branch"]
    args = ["-p", parent] if parent else []
    if git(root, "config", "--bool", "--default", "false", "commit.gpgSign").strip() == b"true":
        args.append("-S")
    try:
        oid = (
            git(
                root,
                "commit-tree",
                tree,
                *args,
                "-F",
                "-",
                data=(body.message.removesuffix("\n") + "\n").encode(),
            )
            .decode()
            .strip()
        )
    except ValueError:
        raise ValueError("Check Git author and signing settings before retrying.") from None
    ready(workspace, state["revision"])
    # A different client can still commit while signing. Publish only against the reviewed parent.
    try:
        git(
            root,
            "update-ref",
            "--no-deref",
            "-m",
            "commit: " + body.message.strip().split("\n", 1)[0],
            ref,
            oid,
            parent or "0" * len(oid),
        )
    except ValueError:
        raise ValueError("Check git status and git log before retrying. " + STALE) from None
    return {"commit": oid}


class CommitTree(Tree):
    """Read definitions directly from a commit, without checking it out or running filters."""

    def __init__(self, root, oid):
        self.root = root
        self.entries = {}
        self.spellings = {}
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
            key = path_key(path)
            if self.spellings.setdefault(key, path) != path:
                self.spellings[key] = None
            if not private(path.name):
                self.children.setdefault(path.parent, []).append(path.name)

    def check_spelling(self, path):
        if self.spellings.get(path_key(path), path) != path:
            raise ValueError("Use consistent case and Unicode spelling for Studio paths.")

    def names(self, path):
        if self.kind(path) == "file":
            raise ValueError("Expected a directory for Studio files.")
        return sorted(self.children.get(path, []))

    def kind(self, path):
        if not path.parts:
            return "dir"
        relative(str(path))
        self.check_spelling(path)
        if path.parent.parts and self.kind(path.parent) == "file":
            raise ValueError("Expected a directory for Studio files.")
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
    definitions = Definitions(tree, mapping) if mapping is not None else None
    parse(definitions.source if definitions else tree.read(SINGLE))

    # An ignored file can become part of the target mapping without appearing in Git status.
    paths = [CONFIG, SINGLE]
    if definitions and not definitions.layout.studio.file:
        paths.append(Path(path_key(definitions.root)))
    ignored = git(
        root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"
    )
    for name in ignored.split(b"\0"):
        if not name:
            continue
        path = Path(path_key(os.fsdecode(name)))
        # read-tree -u may overwrite ignored files, including inside a replaced directory.
        for entry in (path, *path.parents):
            if str(entry) in tree.spellings:
                target = tree.spellings[str(entry)]
                if entry == path or target is None or tree.entries[target][0] != "040000":
                    raise ValueError("Move ignored files that overlap the incoming checkout.")
        if not any(private(p) for p in path.parts) and any(
            path.is_relative_to(target) or target.is_relative_to(path) for target in paths
        ):
            raise ValueError(
                "Move ignored entries outside the target Studio paths before switching."
            )
    if git(
        root, "config", "--bool", "--default", "false", "core.sparseCheckout"
    ).strip() == b"true" or any(
        row.startswith((b"S ", b"s ")) or row[:1].islower()
        for row in git(root, "ls-files", "-v", "-z").split(b"\0")
    ):
        raise ValueError("Use a full checkout without hidden index changes.")
    check_filters(root, oid, tree.entries)


def check_filters(root, oid, paths):
    # Apple Git 2.39 can read the target's attributes through a temporary index.
    with TemporaryDirectory() as folder:
        index = Path(folder) / "index"
        git(root, "read-tree", oid, index=index)
        attrs = git(
            root,
            "check-attr",
            "--cached",
            "-z",
            "--stdin",
            "filter",
            "working-tree-encoding",
            index=index,
            data=b"".join(os.fsencode(p) + b"\0" for p in paths),
        )
    if any(value not in (b"unspecified", b"unset") for value in attrs.split(b"\0")[2::3]):
        raise ValueError("Handle worktree filters and encodings in your Git client.")


def supported_branch(name):
    return (
        bool(name)
        and len(name) <= 240
        and not name.startswith("-")
        and name not in ("HEAD", "@")
        and name.isprintable()
    )


def branches(workspace):
    raw = git(
        checkout(workspace),
        "for-each-ref",
        "--format=%(refname:strip=2) %(objectname)",
        "refs/heads/",
    )
    result = {}
    for line in raw.split(b"\n"):
        name, _, oid = line.partition(b" ")
        if supported_branch(os.fsdecode(name)):
            result[name.decode()] = oid.decode()
    return result


def _pin_branch(root, name, target):
    # Reftable locks all refs, which would prevent switch from updating HEAD after writing files.
    storage = git(root, "rev-parse", "--show-ref-format").strip()
    if storage not in (b"files", b"--show-ref-format"):  # Older Git echoes unknown options.
        raise ValueError("Use your Git client to switch branches with this reference storage.")
    return ref_transaction(root, f"verify refs/heads/{name} {target}")


@contextmanager
def ref_transaction(root, instruction):
    # Prepare takes the ref locks. EOF aborts the transaction if the checkout fails.
    with subprocess.Popen(
        [
            "git",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            *NO_HOOKS,
            "update-ref",
            "--stdin",
        ],
        cwd=root,
        env=git_environment(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as tx:
        finish = None
        try:
            tx.stdin.write(f"{instruction}\nprepare\n".encode())
            tx.stdin.flush()
            if (
                not select.select([tx.stdout], [], [], 15)[0]
                or tx.stdout.readline() != b"prepare: ok\n"
            ):
                raise ValueError(STALE)
            yield
            finish = b"commit\n"
        finally:
            try:
                output, _ = tx.communicate(finish, timeout=15)
            except subprocess.TimeoutExpired:
                tx.kill()
                raise ValueError(
                    "Git timed out. Check git status and git log before retrying."
                ) from None
            if finish and (tx.returncode or output != b"commit: ok\n"):
                raise ValueError(
                    "Git could not finish. Check git status and git log before retrying."
                )


def switch(workspace, body):
    state = ready(workspace, body.revision)
    root = workspace.path.parent
    name = body.name
    if not state["commit"]:
        raise ValueError("Make a first commit before working on a branch.")
    if not supported_branch(name):
        raise ValueError("Choose a valid local branch name.")
    git(root, "check-ref-format", "refs/heads/" + name)
    check_hooks(root, "post-checkout", "post-index-change", "reference-transaction")
    if body.target is None:
        git(
            root,
            *NO_HOOKS,
            "switch",
            "--no-overwrite-ignore",
            "--no-recurse-submodules",
            "-c",
            name,
            state["commit"],
        )
    else:
        if state["files"] or state["hidden"]:
            raise ValueError("Commit or move pending changes before switching branches.")
        if branches(workspace).get(name) != body.target:
            raise ValueError(STALE)
        validate_target(root, body.target)
        ready(workspace, body.revision)
        with _pin_branch(root, name, body.target):
            git(
                root,
                *NO_HOOKS,
                "switch",
                "--no-overwrite-ignore",
                "--no-guess",
                "--no-recurse-submodules",
                "--",
                name,
            )
    verify_checkout(workspace, name, body.target or state["commit"], validate=bool(body.target))
    return {"branch": name}


def verify_checkout(workspace, branch, oid, *, validate=True):
    after = status(workspace)
    if after["branch"] != branch or after["commit"] != oid:
        raise ValueError(
            "The branch changed during the switch or pull. Check git status and git log."
        )
    if validate:
        try:
            parse(read_checkout(workspace.path.parent))
        except (OSError, ValueError):
            raise ValueError(
                "Git updated the checkout but the project is invalid. Inspect it in your Git client."
            ) from None
