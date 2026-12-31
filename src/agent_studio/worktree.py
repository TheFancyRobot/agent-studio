"""Read and update declared files without following links or entering another checkout."""

import fnmatch
import os
import stat
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from unicodedata import normalize
from uuid import uuid4

from .checkouts import identity_of

YAML = {".yml", ".yaml"}
DATA = YAML | {".json", ".md", ".toml", ".ts"}


def path_key(path):
    # Order combining marks before folding. Some marks fold into letters (e.g. U+0345).
    return normalize("NFC", normalize("NFD", str(path)).casefold())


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

    def read(self, path, *, optional=False, limit=256000, parent=None):
        relative(str(path))
        return self._read(path, optional=optional, limit=limit, parent=parent)

    def git_attributes(self, directory):
        return self._read(directory / ".gitattributes", optional=True, limit=256000, parent=None)

    def _read(self, path, *, optional, limit, parent):
        try:
            with self.directory(path.parent) if parent is None else nullcontext(parent) as folder:
                fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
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

    def replace(self, path, old, new, *, restore_mode=None):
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
                        elif restore_mode is not None:
                            os.fchmod(fd, restore_mode)
                        os.fsync(fd)
                if self.read(path, optional=True, limit=1024000, parent=parent) != old:
                    raise ValueError(f"{path} changed. Reload before saving.")
                with self.directory(path.parent) as current:
                    if not os.path.samestat(os.fstat(parent), os.fstat(current)):
                        raise ValueError(f"Directory for {path} changed. Reload before saving.")
                if new is None:
                    mode = os.stat(path.name, dir_fd=parent, follow_symlinks=False).st_mode
                    os.unlink(path.name, dir_fd=parent)
                    return mode & 0o777
                if old is None:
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
        removed = {}
        with ExitStack() as rollback:
            for path, (old, new) in changes.items():
                if new is None:
                    mode = self.replace(path, old, None)
                    removed[path_key(path)] = mode
                    rollback.callback(self.replace, path, None, old, restore_mode=mode)
                else:
                    if old is None and path_key(path) in removed:
                        self.replace(path, None, new, restore_mode=removed[path_key(path)])
                    else:
                        self.replace(path, old, new)
                    rollback.callback(self.replace, path, new, old)
            yield
            rollback.pop_all()


class PreviewTree(Tree):
    """Check the same mappings and references against proposed files before writing."""

    def __init__(self, tree, changes):
        super().__init__(tree.root, tree.identity)
        self.after = {}
        self.children = {}
        for path, (old, text) in changes.items():
            key = path_key(path)
            # A case-only rename removes the old spelling before adding the new one.
            if key in self.after and (self.after[key] is not None or old is not None):
                raise ValueError(f"Overlapping mappings at {path}.")
            self.after[key] = text
            if text is not None:
                for parent in path.parents:
                    name = path.relative_to(parent).parts[0]
                    self.children.setdefault(path_key(parent), set()).add(name)

    def read(self, path, *, optional=False, limit=256000):
        key = path_key(path)
        if key not in self.after:
            return super().read(path, optional=optional, limit=limit)
        value = self.after[key]
        if (value is None and not optional) or (value is not None and len(value) > limit):
            raise ValueError(f"Missing or oversized file at {path}.")
        return value

    def kind(self, path):
        key = path_key(path)
        if key in self.after:
            return "file" if self.after[key] is not None else None
        return super().kind(path) or ("dir" if key in self.children else None)

    def names(self, path):
        names = {name for name in super().names(path) if path_key(path / name) not in self.after}
        return sorted(names | self.children.get(path_key(path), set()))
