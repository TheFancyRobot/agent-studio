"""Read installed declarations without importing plugin packages."""

import re
from collections import Counter
from importlib.metadata import PackageNotFoundError, entry_points, version

from .sdk import SDK_VERSION, Manifest

GROUP = "agent_studio.manifests"


def _read(entry):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", entry.value):
        raise ValueError
    relative = f"{entry.value}/agent-studio.json"
    if not any(str(file) == relative for file in entry.dist.files or []):
        raise ValueError
    path = entry.dist.locate_file(relative)
    if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
        raise ValueError
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError
    manifest = Manifest.model_validate_json(raw)
    if manifest.id != entry.name or manifest.version != entry.dist.version:
        raise ValueError
    return manifest


def _status(manifest):
    if not manifest.sdk_min <= SDK_VERSION <= manifest.sdk_max:
        return "incompatible"
    for dependency in manifest.dependencies:
        try:
            version(dependency)
        except PackageNotFoundError:
            return "missing dependency"
    return "compatible"


def discover():
    entries = sorted(entry_points(group=GROUP), key=lambda entry: entry.name)
    counts = Counter(entry.name for entry in entries)
    results = []
    for entry in entries:
        try:
            manifest = _read(entry)
        except (ValueError, OSError, RecursionError):
            results.append({"status": "invalid"})
            continue
        status = "duplicate" if counts[entry.name] > 1 else _status(manifest)
        results.append({"status": status, "manifest": manifest.model_dump()})
    return results


def check_plugin(entry, name, capability):
    declarations = list(entry_points(group=GROUP, name=name))
    if not declarations:
        # Older SDK 1 packages expose only target or inference entry points.
        dist = getattr(entry, "dist", None)
        if dist and any(ep.group == GROUP for ep in dist.entry_points):
            raise ValueError(f"Missing plugin manifest for {name}")
        return
    if len(declarations) != 1:
        raise ValueError(f"Duplicate plugin manifest for {name}")
    declaration = declarations[0]
    try:
        manifest = _read(declaration)
    except (ValueError, OSError, RecursionError):
        raise ValueError(f"Invalid plugin manifest for {name}") from None
    if (
        entry.dist.name != declaration.dist.name
        or entry.dist.version != manifest.version
        or entry.dist.locate_file("") != declaration.dist.locate_file("")
        or capability not in manifest.capabilities
    ):
        raise ValueError(f"Plugin manifest does not match {name} for {capability}")
    if (status := _status(manifest)) != "compatible":
        raise ValueError(f"Cannot load plugin {name}: {status}")
