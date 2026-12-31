"""Bind a Git worktree to an operator-owned, private evidence directory."""

import fcntl
import json
import os
import re
import stat
import subprocess
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

from .startup import _user_directory, check_directory, data_home


def _credential_config(env):
    # Keep ordered helpers, empty resets and URL scopes. Let Git match the remote.
    config = subprocess.run(
        [
            "git",
            "config",
            "-z",
            "--get-regexp",
            r"^credential(\..*)?\.(helper|usehttppath|username)$",
        ],
        cwd=_registry(),
        env=env,
        check=False,
        capture_output=True,
        timeout=5,
    )
    if config.returncode not in (0, 1):
        raise ValueError("Check your Git credential settings before cloning.")
    entries = os.fsdecode(config.stdout).split("\0")[:-1]
    offset = int(env.get("GIT_CONFIG_COUNT", 0))
    env["GIT_CONFIG_COUNT"] = str(offset + len(entries))
    for index, entry in enumerate(entries, offset):
        key, separator, value = entry.partition("\n")
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value if separator else "true"


def git_environment():
    # Git must use this checkout, not the parent process's repository or index.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "STUDIO_"))}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    return env


def git(root, *args, isolated=False, index=None, data=None, transport=None, missing_ok=False):
    env = git_environment()
    if index is not None:
        env["GIT_INDEX_FILE"] = os.fspath(index)
    if transport:
        scheme, url = transport
        env.update(GIT_ALLOW_PROTOCOL=scheme)
        if scheme == "https":
            # A URL-specific value takes precedence over a generic -c option.
            env.update(
                GIT_CONFIG_COUNT="1",
                GIT_CONFIG_KEY_0=f"http.{url}.followRedirects",
                GIT_CONFIG_VALUE_0="false",
            )
        # Only contact the reviewed destination, even if Git advertises extra bundles.
        args = (
            "-c",
            "http.followRedirects=false",
            "-c",
            "submodule.recurse=false",
            "-c",
            "transfer.bundleURI=false",
            "-c",
            "fetch.bundleURI=",
            *args,
        )
    if isolated:
        if transport and scheme == "https":
            try:
                _credential_config(env)
            except (OSError, subprocess.TimeoutExpired):
                raise ValueError(
                    "Could not read Git credential settings. Check Git access."
                ) from None
        env.setdefault("GIT_ALLOW_PROTOCOL", "https")
        env.update(
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_SSH_COMMAND="ssh -o BatchMode=yes",
        )
    try:
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=root,
            input=data,
            env=env,
            stderr=subprocess.DEVNULL,
            timeout=90 if isolated or transport else 15,
        )
    except FileNotFoundError:
        raise ValueError("Install Git to use a repository workspace.") from None
    except subprocess.TimeoutExpired:
        if transport:
            raise ValueError("Git timed out. Check the remote branch before retrying.") from None
        raise ValueError("Git took too long. Review this checkout in your Git client.") from None
    except subprocess.CalledProcessError as exc:
        if missing_ok and exc.returncode == 1:
            return b""
        if isolated and transport:
            raise ValueError(
                "Could not clone. Check the repository URL and your HTTPS credential helper "
                "or SSH access. If you need to sign in, clone in Git and add the local repository."
            ) from None
        if transport:
            raise ValueError(
                "Check the destination, Git credentials and remote history before retrying."
            ) from None
        raise ValueError(
            "Cannot use this checkout. Check Git access and the repository root."
        ) from None


def repository(root):
    return next((p for p in (root, *root.parents) if os.path.lexists(p / ".git")), None)


def initialize(root, *, legacy=False):
    if legacy:
        if repository(root.resolve()):
            raise ValueError("Choose a directory outside Git for a legacy workspace.")
        return
    root.mkdir(parents=True, exist_ok=True)
    if not os.path.lexists(root / ".git"):
        if any(root.iterdir()) or repository(root.resolve()):
            raise ValueError(
                "Choose a new empty directory or the root of an existing Git checkout."
            )
        git(root, "init", "--quiet", "--template=")


def add_ignore_rules(root):
    flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(root / ".gitignore", flags, 0o666)
    except OSError:
        raise ValueError("Check .gitignore is writable and not linked.") from None
    with os.fdopen(fd, "a+", encoding="utf-8") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Refusing linked .gitignore")
        f.seek(0)
        existing = f.read().splitlines()
        rules = [".agent-studio/", ".agent-studio-staging/", ".env*"]
        missing = [rule for rule in rules if rule not in existing]
        if missing:
            f.write("\n" + "\n".join(missing) + "\n")


@contextmanager
def exclusive(path, *, wait=False):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Workspace in use. Stop Studio first.") from None
        yield os.fstat(fd)
    finally:
        os.close(fd)


def _registry():
    return data_home() / "agent-studio" / "workspaces"


def _prepare(root=None):
    registry = _registry()
    if any(
        os.path.lexists(p / ".git") or (root is not None and p.exists() and p.samefile(root))
        for p in (registry, *registry.parents)
    ):
        raise ValueError("Choose an application data directory outside the checkout.")
    _user_directory(registry.parent.parent, 0o022)
    _user_directory(registry.parent, 0o022)
    _user_directory(registry, 0o077)
    return registry


def identity_of(root):
    info = root.stat()
    repo = repository(root)
    if repo is None:
        return None
    marker = (repo / ".git").lstat()
    if not (stat.S_ISDIR(marker.st_mode) or stat.S_ISREG(marker.st_mode)):
        raise ValueError("Refusing a linked Git directory.")
    return [
        info.st_dev,
        info.st_ino,
        getattr(info, "st_birthtime", None),
        marker.st_dev,
        marker.st_ino,
        getattr(marker, "st_birthtime", None),
    ]


def read_definition(path, identity, *, newline=None):
    if identity is None:
        with path.open(newline=newline) as stream:
            return stream.read()
    try:
        if identity_of(path.parent) != identity:
            raise ValueError("Checkout changed. Stop Studio and verify the workspace registration.")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8", newline=newline) as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Use a regular unlinked project definition.")
            return stream.read(256001)
    except (OSError, UnicodeError):
        raise ValueError(
            "Check the checkout and use an unlinked UTF-8 project definition."
        ) from None


def _validate_checkout(root):
    if git(root, "rev-parse", "--is-inside-work-tree", "--show-prefix") != b"true\n\n":
        raise ValueError("Choose the root of a Git checkout.")
    if any((root / name).is_symlink() for name in ("studio.yaml", "studio.config.yml")):
        raise ValueError("Refusing a linked project definition in a checkout.")


def _records(registry):
    for folder in sorted(registry.iterdir()):
        if not re.fullmatch("[a-f0-9]{32}", folder.name):
            continue
        check_directory(folder, 0o077)
        file = folder / "checkout.json"
        if not file.is_file() or file.is_symlink():
            raise ValueError("Incomplete workspace registration. Restore the private registry.")
        try:
            record = json.loads(file.read_bytes())
            if not isinstance(record["path"], str) or not isinstance(record["identity"], list):
                raise TypeError
        except (KeyError, TypeError, ValueError):
            raise ValueError(
                "Invalid workspace registration. Restore the private registry."
            ) from None
        yield folder, record


def _bind(folder, root, identity):
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as f:
        try:
            json.dump({"path": str(root), "identity": identity}, f)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, folder / "checkout.json")
        finally:
            Path(f.name).unlink(missing_ok=True)


def _matches(record, root, identity):
    old = Path(record["path"])
    same = old == root or (old.is_dir() and old.samefile(root))
    if same and identity == record["identity"]:
        return True
    if same or identity == record["identity"]:
        raise ValueError(
            "Checkout moved or replaced. Check ags workspace list and explicitly relink."
        )
    return False


def workspaces():
    registry = _registry()
    if not os.path.lexists(registry):
        return []
    check_directory(registry, 0o077)
    with exclusive(registry, wait=True):
        return [
            {"id": folder.name, "path": record["path"], "private": str(folder)}
            for folder, record in _records(registry)
        ]


def registered(id):
    registry = _registry()
    if registry.exists():
        check_directory(registry, 0o077)
        with exclusive(registry, wait=True):
            for folder, record in _records(registry):
                if folder.name == id:
                    root = Path(record["path"])
                    if root.resolve(strict=True) == root and _matches(
                        record, root, identity_of(root)
                    ):
                        return root
                    raise ValueError("Check the registered path and relink the checkout.")
    raise ValueError("Unknown workspace ID. Check ags workspace list.")


@contextmanager
def advertise(folder, port):
    # A crash releases the lock, so a stale file cannot advertise a reused port.
    marker = folder / "service"
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX)
            stream.write(str(port).encode("ascii"))
            stream.flush()
            os.replace(stream.name, marker)
            try:
                yield
            finally:
                marker.unlink(missing_ok=True)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def _port(folder):
    try:
        fd = os.open(folder / "service", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                try:
                    fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    port = int(stream.read(6))
                    if 0 < port <= 65535:
                        return port
    except (OSError, ValueError):
        return None


def picker(current):
    return [
        {
            "name": Path(record["path"]).name,
            "id": record["id"],
            "current": current is not None and current.name == record["id"],
            "port": _port(Path(record["private"])),
        }
        for record in workspaces()
    ]


def _reject_tracked_evidence(root):
    if git(root, "ls-files", "--", ":(icase).agent-studio", ":(icase).agent-studio-staging"):
        raise ValueError("Refusing Git-tracked evidence. Restore a private backup.")


def relink(id, directory):
    root = directory.resolve(strict=True)
    registry = _prepare(root)
    with exclusive(root) as locked_root, exclusive(registry, wait=True):
        if not os.path.samestat(locked_root, root.lstat()):
            raise ValueError("Checkout changed while waiting for the registry.")
        identity = identity_of(root)
        records = list(_records(registry))
        folder = next((d for d, _ in records if d.name == id), None)
        if not folder:
            raise ValueError("Unknown workspace ID. Check ags workspace list.")
        if any(d != folder and _matches(r, root, identity) for d, r in records):
            raise ValueError("This checkout already has its own workspace.")
        if os.path.lexists(root / ".agent-studio") or os.path.lexists(
            root / ".agent-studio-staging"
        ):
            raise ValueError("This checkout already has local history.")
        _validate_checkout(root)
        _reject_tracked_evidence(root)
        with exclusive(folder):
            if identity is None or identity_of(root) != identity:
                raise ValueError("Checkout changed. Check the replacement before relinking.")
            _bind(folder, root, identity)


@contextmanager
def private_root(root, *, create):
    """The caller holds the checkout lock. Keep registration outside version control."""
    root = root.resolve()
    repo = repository(root)
    local = any(os.path.lexists(root / name) for name in (".agent-studio", ".agent-studio-staging"))
    if repo:
        if root != repo and not local:
            raise ValueError("Choose the root of the Git checkout.")
        _reject_tracked_evidence(root)
    if root != repo:
        if os.path.lexists(_registry()):
            for entry in workspaces():
                if Path(entry["path"]) == root:
                    raise ValueError(
                        "Missing Git checkout. Restore it before opening this workspace."
                    )
        yield root
        return

    identity = identity_of(root)
    _validate_checkout(root)
    registry = _prepare(root)
    new = False
    with ExitStack() as stack:
        with exclusive(registry, wait=True):
            if identity is None or identity_of(root) != identity:
                raise ValueError("Checkout changed while waiting for the registry.")
            folder = next((d for d, r in _records(registry) if _matches(r, root, identity)), None)
            if folder:
                if local:
                    raise ValueError(
                        "Conflicting local and private evidence. Preserve both before continuing."
                    )
                if not any(
                    os.path.lexists(folder / name)
                    for name in (".agent-studio", ".agent-studio-staging", "unopened")
                ):
                    raise ValueError(
                        "Missing evidence. Restore the private history before continuing."
                    )
            elif local:
                folder = None
            elif create:
                folder = registry / uuid4().hex
                with tempfile.TemporaryDirectory(dir=registry, prefix=".pending-") as temp:
                    _bind(Path(temp), root, identity)
                    os.rename(temp, folder)
                new = True
            else:
                raise ValueError("No existing workspace history")
            if folder:
                stack.enter_context(exclusive(folder))
        try:
            yield folder or root
        finally:
            if (
                new
                and not (folder / "unopened").exists()
                and not os.path.lexists(folder / ".agent-studio")
                and not os.path.lexists(folder / ".agent-studio-staging")
            ):
                with exclusive(registry, wait=True):
                    retired = folder.with_name(".unused-" + folder.name)
                    folder.rename(retired)
                    (retired / "checkout.json").unlink()
                    retired.rmdir()
