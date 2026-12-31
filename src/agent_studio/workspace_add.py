"""Register operator-selected repositories without opening their private history."""

import os
import re
import stat
from contextlib import nullcontext, suppress
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from pydantic import Field

from . import checkouts
from .definitions import Definitions, read_checkout
from .layouts import CONFIG, discover, load_yaml
from .schema import Schema, digest, parse
from .startup import has_definition
from .worktree import Tree


class Local(Schema):
    path: str = Field(min_length=1, max_length=4096)
    mapping_revision: str | None = None


class Directory(Schema):
    directory: str = Field(min_length=1, max_length=4096)
    revision: str


class Remote(Schema):
    url: str = Field(min_length=1, max_length=2048)
    revision: str


def absolute(value):
    if not isinstance(value, str) or not value.isprintable() or not value.startswith(("/", "~/")):
        raise ValueError("Enter an absolute directory or a path starting with ~/.")
    return Path(value).expanduser().resolve()


def _read(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, encoding="utf-8") as stream:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o022
            or info.st_size > 16384
        ):
            raise ValueError(f"Use a small, owner-controlled regular file for {path.name}.")
        return stream.read(16384)


def _destination(directory, registry):
    home = registry.parent
    if (
        checkouts.repository(directory)
        or (directory.exists() and not directory.is_dir())
        or (directory.is_relative_to(home) and not directory.is_relative_to(home / "checkouts"))
        or any(
            p.name in {".git", ".agent-studio", ".agent-studio-staging"}
            for p in (directory, *directory.parents)
        )
    ):
        raise ValueError(
            "Choose a clone directory outside Git checkouts and private Studio storage."
        )
    return directory


def _settings(registry):
    yaml = registry.parent / "settings.yaml"
    text = _read(yaml)
    source = "default"
    directory = (registry.parent / "checkouts").resolve()
    if text is not None:
        config = load_yaml(text, yaml.name)
        if not isinstance(config, dict) or set(config) != {"clone_directory"}:
            raise ValueError("Set clone_directory in Agent Studio settings.yaml.")
        directory = absolute(config["clone_directory"])
        source = "yaml"
    elif (saved := _read(registry / "clone-directory")) is not None:
        directory = absolute(saved)
        source = "web"
    return {
        "directory": str(directory),
        "source": source,
        "yaml": str(yaml),
        "revision": digest([source, str(directory)]),
    }


def settings(change=None):
    try:
        registry = checkouts._prepare()
        with checkouts.exclusive(registry, wait=True):
            current = _settings(registry)
            if change is None:
                return current
            if current["source"] == "yaml":
                raise ValueError(
                    "settings.yaml controls the clone directory. Edit it and reopen this form."
                )
            if change.revision != current["revision"]:
                raise ValueError("Clone directory changed. Reopen the form before saving.")
            directory = _destination(absolute(change.directory), registry)
            with NamedTemporaryFile(dir=registry, mode="w", delete=False) as temp:
                try:
                    temp.write(str(directory))
                    temp.flush()
                    os.replace(temp.name, registry / "clone-directory")
                finally:
                    Path(temp.name).unlink(missing_ok=True)
            return _settings(registry)
    except (OSError, UnicodeError):
        raise ValueError(
            "Check permissions and UTF-8 text in Studio’s settings and data directory."
        ) from None


def clone(remote):
    match = re.fullmatch(
        r"(?:(https://|ssh://(?:[\w][\w.-]*@)?)[\w][\w.-]*(?::[0-9]{1,5})?/|[\w.]+@[\w][\w.-]*:)"
        r"(?:[\w-][\w.-]*/)*([\w-][\w.-]*)/?",
        remote.url,
        re.ASCII,
    )
    if not match:
        raise ValueError("Use a credential-free HTTPS or SSH Git URL.")
    name = match[2].removesuffix(".git")
    scheme = "https" if match[1] == "https://" else "ssh"
    current = settings()
    if current["revision"] != remote.revision:
        raise ValueError("Clone directory changed. Reopen the form before cloning.")
    try:
        parent = _destination(Path(current["directory"]), checkouts._registry())
        destination = parent / name
        if os.path.lexists(destination):
            raise ValueError(
                "That folder already exists. Add it locally or change the clone directory."
            )
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if parent.resolve() != parent:
            raise ValueError("Clone directory changed. Reopen the form before cloning.")
        with TemporaryDirectory(dir=parent) as tmp:
            root = Path(tmp) / "checkout"
            checkouts.git(
                parent,
                "clone",
                "--no-local",
                "--template=",
                "--no-recurse-submodules",
                "--",
                remote.url,
                str(root),
                transport=scheme,
            )
            # Git also returns success when the remote names a missing default branch.
            if not checkouts.git(
                root, "for-each-ref", "--count=1", "refs/heads/", public=True
            ) and checkouts.git(root, "for-each-ref", "--count=1", "refs/remotes/", public=True):
                raise ValueError(
                    "Default branch unavailable. Fix it or clone a branch in your Git client "
                    "and add the local repository."
                )
            if settings()["revision"] != remote.revision or parent.resolve() != parent:
                raise ValueError("Clone directory changed. Reopen the form before cloning.")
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
        return {"path": str(destination)}
    except OSError:
        raise ValueError(
            "Choose a writable clone directory with no existing destination."
        ) from None


def add(local):
    try:
        root = absolute(local.path)
        if checkouts.repository(root) != root:
            raise ValueError("Choose the root directory of an existing Git repository.")
        if any(entry["path"] == str(root) for entry in checkouts.workspaces()):
            raise ValueError("This repository is already registered. Refresh the workspace list.")
        with (
            checkouts.exclusive(root) as locked,
            checkouts.private_root(root, create=True) as folder,
        ):
            if not os.path.samestat(locked, root.lstat()):
                raise ValueError("Checkout changed. Verify the repository and try again.")
            if folder == root:
                raise ValueError("This checkout has in-place history. Use ags open with its path.")
            if any(
                (folder / name).exists()
                for name in ("unopened", ".agent-studio", ".agent-studio-staging")
            ):
                raise ValueError(
                    "This repository is already registered. Refresh the workspace list."
                )
            edit = nullcontext()
            if has_definition(root):
                if local.mapping_revision is not None:
                    raise ValueError(
                        "A definition now exists. Review the checkout and add it again."
                    )
                parse(read_checkout(root))
            else:
                tree = Tree(root, checkouts.identity_of(root))
                text = discover(tree)
                catalog = Definitions(tree, text).catalog()
                revision = digest([tree.identity, catalog["mapping_revision"]])
                if local.mapping_revision is None:
                    return {"path": str(root), "config": text, "mapping_revision": revision}
                if local.mapping_revision != revision:
                    raise ValueError("Checkout or mapping changed. Review it again before saving.")
                edit = tree.edit({CONFIG: (None, text)})
            with edit:
                (folder / "unopened").touch(mode=0o600, exist_ok=False)
            return {"id": folder.name, "name": root.name}
    except OSError:
        raise ValueError("Check the local repository path and directory permissions.") from None
