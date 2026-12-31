"""Git's index and working copy for the active local checkout."""

import os
from difflib import unified_diff
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from . import checkouts
from .checkouts import git
from .schema import digest
from .worktree import Tree, relative

MAX_FILE = 1_024_000
STALE = "Git changed. Refresh the list and review the changes again."


def checkout(workspace):
    root = workspace.path.parent
    try:
        identity = checkouts.identity_of(root)
    except OSError:
        identity = None
    if (
        not workspace.checkout_name
        or identity != workspace.checkout
        or git(root, "rev-parse", "--show-toplevel") != os.fsencode(root) + b"\n"
    ):
        raise ValueError("Reopen the registered Git checkout.")
    return root


def _allowed(tree, path, deleted):
    try:
        if path == ".gitignore":
            file = tree.root / path
            return (
                deleted
                or not os.path.lexists(file)
                or (not file.is_symlink() and file.is_file() and file.stat().st_nlink == 1)
            )
        name = relative(path)
        # A removed entry may now have a file for a parent, or itself be a directory.
        return deleted or tree.kind(name) in (None, "file")
    except (ValueError, OSError):
        return False


def status(workspace):
    root = checkout(workspace)
    tree = Tree(root, workspace.checkout)
    raw = git(
        root,
        "status",
        "--porcelain=v2",
        "-z",
        "--branch",
        "--no-renames",
        "--untracked-files=all",
        "--ignore-submodules=none",
    )
    if len(raw) > 8_000_000 or raw.count(b"\0") > 20_010:
        raise ValueError("Too many Git changes. Review them in your Git client first.")
    headers = {}
    files = {}
    hidden = 0
    conflicts = 0
    for line in raw.split(b"\0"):
        if not line:
            continue
        if line.startswith(b"# "):
            _, name, value = line.decode().split(" ", 2)
            headers[name] = value
            continue
        conflict = line.startswith(b"u ")
        conflicts += conflict
        if line.startswith(b"? "):
            name, xy = line[2:], ".?"
            modes = []
            head = index = None
        elif line.startswith((b"1 ", b"u ")):
            parts = line.split(b" ", 10 if conflict else 8)
            name, xy = parts[-1], parts[1].decode()
            modes = parts[3 : 7 if conflict else 6]
            head, index = (None, None) if conflict else parts[6:8]
        else:
            raise ValueError("Unexpected Git status. Review this checkout in your Git client.")
        path = os.fsdecode(name)
        if (
            not path.isprintable()
            or any(mode not in (b"000000", b"100644", b"100755") for mode in modes)
            or not _allowed(tree, path, not conflict and "D" in xy)
        ):
            hidden += 1
            continue
        # Git reports a staged deletion and a recreated untracked file separately.
        if xy == ".?" and path in files:
            files[path]["unstaged"] = "?"
            continue
        files[path] = {
            "path": path,
            "staged": None if conflict or xy[0] == "." else xy[0],
            "unstaged": None if conflict or xy[1] == "." else xy[1],
            "conflict": conflict,
            "head": head.decode() if head and head.strip(b"0") else None,
            "index": index.decode() if index and index.strip(b"0") else None,
            "modes": [m.decode() for m in modes],
        }
    branch = headers["branch.head"]
    oid = headers["branch.oid"]
    if (
        branch == "(detached)"
        and oid != "(initial)"
        and git(root, "rev-parse", "--symbolic-full-name", "HEAD").strip() == b"HEAD"
    ):
        branch = None
    counts = headers.get("branch.ab", "").split()
    return {
        "branch": branch,
        "commit": None if oid == "(initial)" else oid,
        "upstream": headers.get("branch.upstream"),
        "ahead": int(counts[0]) if counts and counts[0][1:].isdigit() else None,
        "behind": -int(counts[1]) if counts and counts[1][1:].isdigit() else None,
        "files": list(files.values()),
        "hidden": hidden,
        "conflicts": conflicts,
        "revision": digest([workspace.preview_session, branch, raw.hex()]),
    }


def _blob(root, oid):
    if not oid:
        return None
    if int(git(root, "cat-file", "-s", oid)) > MAX_FILE:
        raise ValueError("Review files larger than 1 MB in your Git client.")
    return git(root, "cat-file", "blob", oid).decode()


def _working(workspace, path):
    root = workspace.path.parent
    if path == ".gitignore":
        text = checkouts.read_definition(root / path, workspace.checkout, newline="")
        if len(text) > 256000:
            raise ValueError("Review this large ignore file in your Git client.")
        return text
    return Tree(root, workspace.checkout).read(relative(path), limit=MAX_FILE)


def _snapshot(tree, path, after, folder):
    name = Path(path) if path == ".gitignore" else relative(path)
    snapshot = Path(folder) / name
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_bytes(after.encode())
    for parent in name.parents:
        attributes = tree.git_attributes(parent)
        if attributes is not None:
            (Path(folder) / parent / ".gitattributes").write_bytes(attributes.encode())
    # An optional filter that depends on other checkout files can silently
    # fall back to raw text in the temporary tree.
    worktree = "--work-tree=" + folder
    attr = git(tree.root, worktree, "check-attr", "-z", "filter", "--", path)
    if attr.split(b"\0")[2] not in (b"unspecified", b"unset"):
        raise ValueError("Review files with custom Git filters in your Git client.")


def patch(path, before, after, *, root=None, folder=None):
    for text in (before, after):
        if text is not None and ("\0" in text or len(text.encode()) > MAX_FILE):
            raise ValueError("Review binary files or files larger than 1 MB in your Git client.")
    left = StringIO(before or "").readlines()
    right = StringIO(after or "").readlines()
    if len(left) + len(right) > 4000:
        raise ValueError("Review this long file in your Git client.")
    if folder is not None and after is not None:
        diff = git(
            root,
            "--work-tree=" + folder,
            "-c",
            "core.fileMode=false",
            "--literal-pathspecs",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            "--no-relative",
            "--no-prefix",
            "--",
            path,
        )
        if len(diff) > 2 * MAX_FILE + 128000:
            raise ValueError("Review this large diff in your Git client.")
        text = diff.decode().rstrip("\n")
        body = text.partition("\n--- ")[2]
        return "--- " + body if body else text
    lines = unified_diff(
        left,
        right,
        path if before is not None else "/dev/null",
        path if after is not None else "/dev/null",
    )
    return "\n".join(
        line[:-1] if line.endswith("\n") else line + "\n\\ No newline at end of file"
        for line in lines
    )


def reviewed_file(workspace, path, revision, folder):
    state = status(workspace)
    row = next((r for r in state["files"] if r["path"] == path), None)
    if not row or state["revision"] != revision:
        raise ValueError(STALE)
    if row["conflict"]:
        raise ValueError("Resolve conflicts in your Git client and refresh the list.")
    root = workspace.path.parent
    try:
        indexed = _blob(root, row["index"])
        diffs = {}
        current = mode = None
        if row["staged"]:
            diffs["staged"] = patch(path, _blob(root, row["head"]), indexed)
        if row["unstaged"]:
            current = None if row["unstaged"] == "D" else _working(workspace, path)
            if current is not None:
                _snapshot(Tree(root, workspace.checkout), path, current, folder)
                if row["unstaged"] != "?":
                    mode = row["modes"][2]
                else:
                    trust = git(
                        root, "config", "--bool", "--default", "true", "core.fileMode"
                    ).strip()
                    mode = (
                        "100755"
                        if trust == b"true" and (root / path).lstat().st_mode & 0o100
                        else "100644"
                    )
            diffs["unstaged"] = patch(
                path,
                indexed,
                current,
                root=root,
                folder=None if row["unstaged"] == "?" else folder,
            )
    except (OSError, UnicodeError):
        raise ValueError("Review unreadable or binary files in your Git client.") from None
    if status(workspace)["revision"] != revision:
        raise ValueError(STALE)
    diffs["file_revision"] = digest([revision, path, diffs, current, mode])
    return diffs, row, current, mode


def review(workspace, path, revision):
    with TemporaryDirectory() as folder:
        return reviewed_file(workspace, path, revision, folder)[0]
