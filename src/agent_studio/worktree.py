"""Read and update declared files without following links or entering another checkout."""

import fnmatch
import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

from .checkouts import identity_of

YAML = {".yml", ".yaml"}
DATA = YAML | {".json", ".md", ".toml", ".ts"}


def private(name):
    return (
        name.startswith(".")
        or name.casefold() == "node_modules"
        or name.casefold().endswith((".key", ".pem", ".p12", ".pfx"))
    )


def relative(value, *, pattern=False):
    if (
        not isinstance(value, str)
        or not value.strip()
        or value.startswith("/")
        or len(value) > 1024
        or any(ord(c) < 32 or c in "\\:" for c in value)
        or (not pattern and any(c in value for c in "*?[]"))
    ):
        raise ValueError("Use a relative checkout path.")
    path = Path(value)
    if len(path.parts) > 32 or any(private(part) for part in path.parts):
        raise ValueError("Use a public path inside the checkout.")
    return path


class Tree:
    def __init__(self, root, identity):
        self.root, self.identity = root, identity
        self.remaining = 20000

    @contextmanager
    def directory(self, path, *, create=False):
        if not self.identity or identity_of(self.root) != self.identity:
            raise ValueError("Checkout changed. Reopen the workspace.")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(self.root, flags)
        try:
            info = os.fstat(fd)
            if [info.st_dev, info.st_ino] != self.identity[:2]:
                raise ValueError("Checkout changed. Reopen the workspace.")
            for part in relative(str(path)).parts:
                if create:
                    try:
                        os.mkdir(part, dir_fd=fd)
                    except FileExistsError:
                        pass
                try:
                    child = os.open(part, flags, dir_fd=fd)
                except NotADirectoryError:
                    raise ValueError(f"Expected an unlinked directory at {path}.") from None
                os.close(fd)
                fd = child
                try:
                    os.stat(".git", dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                raise ValueError(f"Refusing a nested checkout at {path}.")
            yield fd
        finally:
            os.close(fd)

    def read(self, path, *, optional=False, limit=256000):
        relative(str(path))
        try:
            with self.directory(path.parent) as parent:
                fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, encoding="utf-8", newline="") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError(f"Expected a regular, unlinked file at {path}.")
                source = stream.read(limit + 1)
                if len(source) > limit:
                    raise ValueError(f"File exceeds {limit:,} characters at {path}.")
                return source
        except FileNotFoundError:
            if optional:
                return None
            raise ValueError(f"Missing file at {path}.") from None
        except (OSError, UnicodeError):
            raise ValueError(f"Expected a readable, unlinked UTF-8 file at {path}.") from None

    def kind(self, path):
        if not path.parts:
            return "dir"
        relative(str(path))
        try:
            with self.directory(path.parent) as parent:
                info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if stat.S_ISDIR(info.st_mode):
            return "dir"
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            return "file"
        raise ValueError(f"Refusing linked or special file at {path}.")

    def names(self, path):
        try:
            with self.directory(path) as fd, os.scandir(fd) as entries:
                names = []
                for entry in entries:
                    self.remaining -= 1
                    if self.remaining < 0:
                        raise ValueError("Too many entries. Narrow the workspace mappings.")
                    if not private(entry.name):
                        names.append(entry.name)
                return sorted(names)
        except FileNotFoundError:
            return []

    def match(self, base, pattern, extensions):
        """Return (file, logical ID) relative to the non-wildcard part of each mapping."""
        parts = relative(pattern, pattern=True).parts
        while parts and not any(c in parts[0] for c in "*?["):
            base /= parts[0]
            parts = parts[1:]
        if not parts:
            kind = self.kind(base)
            if kind == "file":
                if pattern.endswith("/") or base.suffix.lower() not in extensions:
                    raise ValueError(f"Unsupported mapped file at {base}.")
                return [(base, base.stem)]
            if not kind and not pattern.endswith("/"):
                raise ValueError(f"Missing mapped path at {base}.")
            parts = ("**", "*")
        if parts.count("**") > 1 or parts[-1] == "**":
            raise ValueError("Use one recursive ** directory followed by a file pattern.")

        def walk(folder, filters):
            if filters[0] == "**":
                yield from walk(folder, filters[1:])
            for name in self.names(folder):
                if not fnmatch.fnmatchcase(name, filters[0]):
                    continue
                path = folder / name
                kind = self.kind(path)
                if kind == "dir" and len(filters) > 1:
                    yield from walk(path, filters if filters[0] == "**" else filters[1:])
                elif kind == "file" and len(filters) == 1 and path.suffix.lower() in extensions:
                    yield path, str(path.relative_to(base).with_suffix(""))

        return sorted(walk(base, parts))

    def replace(self, path, old, new):
        relative(str(path))
        with self.directory(path.parent, create=old is None) as parent:
            temp = ".studio-" + uuid4().hex
            if new is not None:
                fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
            try:
                if new is not None:
                    with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                        stream.write(new)
                        stream.flush()
                        if old is not None:
                            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                            os.fchmod(fd, info.st_mode & 0o777)
                        os.fsync(fd)
                if self.read(path, optional=True, limit=1024000) != old:
                    raise ValueError(f"{path} changed. Reload before saving.")
                if new is None:
                    os.unlink(path.name, dir_fd=parent)
                elif old is None:
                    os.link(temp, path.name, src_dir_fd=parent, dst_dir_fd=parent)
                else:
                    os.replace(temp, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            finally:
                if new is not None:
                    try:
                        os.unlink(temp, dir_fd=parent)
                    except FileNotFoundError:
                        pass

    @contextmanager
    def edit(self, changes):
        with ExitStack() as rollback:
            for path, (old, new) in changes.items():
                self.replace(path, old, new)
                rollback.callback(self.replace, path, new, old)
            yield
            rollback.pop_all()
