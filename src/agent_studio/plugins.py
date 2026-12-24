"""Read installed declarations without importing plugin packages."""

import asyncio
import csv
import json
import re
from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from importlib import metadata
from importlib.metadata import distribution
from importlib.util import find_spec
from inspect import iscoroutinefunction
from pathlib import Path
from zipfile import BadZipFile

if __name__ == "__main__":
    # The offline checker must not load Pydantic extensions while importing the SDK.
    import os

    os.environ["PYDANTIC_DISABLE_PLUGINS"] = "__all__"

from .sdk import SDK_VERSION, Judgment, Manifest

GROUP = "agent_studio.manifests"
INVALID_METADATA = (
    AttributeError,
    BadZipFile,
    KeyError,
    ValueError,
    OSError,
    RecursionError,
    TypeError,
    ImportError,
    csv.Error,
)


def entry_points(**filters):
    """Read plugins separately so an unreadable neighbor cannot hide healthy plugins."""
    try:
        return metadata.entry_points(**filters)
    except INVALID_METADATA:
        pass
    seen = set()
    points = []
    for dist in metadata.distributions():
        try:
            # Match importlib.metadata's precedence even if METADATA omits or misstates Name.
            name = dist._normalized_name
            if name not in seen:
                seen.add(name)
                points.extend(dist.entry_points.select(**filters))
        except INVALID_METADATA:
            continue
    return points


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    return fields


def _read(entry):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", entry.value):
        raise ValueError
    relative = f"{entry.value}/agent-studio.json"
    if not any(str(file) == relative for file in entry.dist.files or []):
        raise ValueError
    path = entry.dist.locate_file(relative)
    if (
        not isinstance(path, Path)
        or not path.is_file()
        or path.is_symlink()
        or path.parent.is_symlink()
    ):
        raise ValueError
    # Only resolve a top-level name. Looking up a submodule would import its parent.
    spec = find_spec(entry.value)
    locations = spec.submodule_search_locations if spec else None
    if not locations or len(locations) != 1 or not path.parent.samefile(locations[0]):
        raise ValueError
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError
    manifest = Manifest.model_validate(json.loads(raw, object_pairs_hook=_unique_fields))
    if manifest.id != entry.name or manifest.version != entry.dist.metadata.get("Version"):
        raise ValueError
    return manifest


def _status(manifest):
    if not manifest.sdk_min <= SDK_VERSION <= manifest.sdk_max:
        return "incompatible"
    for dependency in manifest.dependencies:
        try:
            if not distribution(dependency).metadata.get("Version"):
                return "missing dependency"
        except INVALID_METADATA:
            return "missing dependency"
    return "compatible"


def _check_factory(entry, declaration, manifest, capability):
    name = manifest.id
    try:
        module, attr = entry.module, entry.attr
    except (AttributeError, AssertionError, ValueError):
        raise ValueError(f"Invalid {capability} registration for {name}") from None
    if (
        # Neighboring installations can report the same Name and Version in METADATA.
        entry.dist._normalized_name != declaration.dist._normalized_name
        or entry.dist.name != declaration.dist.name
        or entry.dist.version != manifest.version
        or entry.dist.locate_file("") != declaration.dist.locate_file("")
        or module.partition(".")[0] != declaration.value
        or not attr
        or not all(part.isidentifier() for part in (module + "." + attr).split("."))
        or capability not in manifest.capabilities
    ):
        raise ValueError(f"Plugin manifest does not match {name} for {capability}")
    if capability in {"judge", "simulator", "evaluator"} and "evidence" not in manifest.access:
        raise ValueError(f"{capability} plugin {name} must declare evidence access")


def _registration_status(declaration, manifest, groups):
    for capability in manifest.capabilities:
        group = (
            "agent_studio.inference" if capability == "inference" else f"agent_studio.{capability}s"
        )
        if group not in groups:
            groups[group] = {}
            for factory in entry_points(group=group):
                groups[group].setdefault(factory.name, []).append(factory)
        matches = groups[group].get(manifest.id, [])
        if len(matches) != 1:
            return f"{'duplicate' if matches else 'missing'} {capability} factory"
        try:
            _check_factory(matches[0], declaration, manifest, capability)
        except INVALID_METADATA:
            return f"invalid {capability} registration"
    return "compatible"


def discover():
    entries = sorted(entry_points(group=GROUP), key=lambda entry: entry.name)
    counts = Counter(entry.name for entry in entries)
    results = []
    groups = {}
    for entry in entries:
        try:
            manifest = _read(entry)
        except INVALID_METADATA:
            row = {"status": "invalid"}
            try:
                # Match installed distribution metadata independently of the failed declaration.
                dist = entry.dist
                name = dist.name
                if (
                    re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9._-]{0,126}[a-zA-Z0-9])?", name)
                    and re.sub(r"[-_.]+", "_", name.lower()) == dist._normalized_name
                    and isinstance(dist.locate_file(""), Path)
                    and distribution(name).locate_file("") == dist.locate_file("")
                ):
                    row["distribution"] = name
            except INVALID_METADATA:
                pass
            results.append(row)
            continue
        status = "duplicate" if counts[entry.name] > 1 else _status(manifest)
        if status == "compatible":
            status = _registration_status(entry, manifest, groups)
        results.append({"status": status, "manifest": manifest.model_dump()})
    return results


def check_plugin(entry, name, capability) -> str | None:
    """Return the declared release, or None for a legacy factory."""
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
    except INVALID_METADATA:
        raise ValueError(f"Invalid plugin manifest for {name}") from None
    _check_factory(entry, declaration, manifest, capability)
    if (status := _status(manifest)) != "compatible":
        raise ValueError(f"Cannot load plugin {name}: {status}")
    return manifest.version


@dataclass(frozen=True)
class RolePlugin:
    name: str
    capability: str
    version: str
    invoke: Callable

    def identity(self):
        return {
            "model": f"{self.capability}:{self.name}",
            "plugin": self.name,
            "version": self.version,
        }

    async def apply(self, prompt, events):
        try:
            async with asyncio.timeout(90):
                result = await self.invoke(prompt, deepcopy(events))
            if self.capability in {"judge", "evaluator"}:
                if type(result) is not Judgment:
                    raise ValueError
                return Judgment.model_validate(result.model_dump(warnings="error"))
            if result is None:
                return None
            if type(result) is not str or not result.strip() or len(result) > 8000:
                raise ValueError
            return result.strip()
        except Exception:  # noqa: BLE001 - plugin errors can contain private evidence
            raise ValueError(f"{self.capability} plugin failed") from None


def load_role(name, capability):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name):
        raise ValueError(f"Invalid {capability} plugin name")
    matches = entry_points(group=f"agent_studio.{capability}s", name=name)
    if len(matches) != 1:
        raise ValueError(f"Duplicate or unavailable {capability} plugin {name}")
    (entry,) = matches
    release = check_plugin(entry, name, capability)
    if release is None:
        raise ValueError(f"Missing plugin manifest for {name}")
    try:
        provider = entry.load()()
        method = getattr(
            provider,
            {
                "judge": "judge",
                "simulator": "next_turn",
                "evaluator": "evaluate",
                "reporter": "render",
                "integration": "publish",
            }[capability],
        )
        if (
            type(provider.api) is not int
            or provider.api != SDK_VERSION
            or provider.version != release
            or not iscoroutinefunction(method)
        ):
            raise ValueError
    except Exception:  # noqa: BLE001 - withhold third-party errors
        raise ValueError(f"Cannot load {capability} plugin {name}") from None
    return RolePlugin(name, capability, release, method)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Check an installed plugin without loading its factories."
    )
    parser.add_argument("id")
    name = parser.parse_args().id
    row = next((r for r in discover() if r.get("manifest", {}).get("id") == name), None)
    if not row:
        raise SystemExit(
            "Plugin manifest missing or invalid. Check the ID, installed wheel and environment."
        )
    if row["status"] != "compatible":
        raise SystemExit(row["status"])
    print(f"{name} {row['manifest']['version']} compatible with SDK {SDK_VERSION}")
