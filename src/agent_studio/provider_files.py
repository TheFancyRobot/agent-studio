"""Local source editing for declared data files only."""

import json
import re
import tomllib
from pathlib import Path

from pydantic import Field

from .definitions import Definitions, file_diff
from .layouts import CONFIG, load_yaml, vapi_backup
from .schema import Name, Schema, digest, unique_fields
from .worktree import PreviewTree, relative


class NewResource(Schema):
    provider: Name
    environment: Name
    kind: Name
    id: Name
    extension: str


class Edit(Schema):
    edit_revision: str
    target: str | NewResource
    source: str = Field(min_length=1, max_length=1024000)


class Save(Edit):
    preview_revision: str


def _json(source):
    def invalid(_):
        raise ValueError

    return json.loads(source, object_pairs_hook=unique_fields, parse_constant=invalid)


def parse_file(path, source):
    ext = path.suffix.lower()
    if ext == ".md":
        lines = source.splitlines()
        if not lines or lines[0] != "---" or "---" not in lines[1:]:
            raise ValueError("Enclose the assistant YAML header between two lines of three dashes.")
        source = "\n".join(lines[1 : lines.index("---", 1)])
    try:
        if ext == ".json":
            data = _json(source)
        elif ext == ".toml":
            data = tomllib.loads(source)
        else:
            data = load_yaml(source, path)
    except (ValueError, RecursionError, OverflowError):
        raise ValueError(f"Invalid data in {path}. Check syntax and duplicate fields.") from None
    if not isinstance(data, dict) or not data or not all(isinstance(key, str) for key in data):
        raise ValueError("Use a non-empty object with named fields.")
    return data


def missing_references(data, rows, provider, environment):
    # Only direct GitOps references are resolved. Never expand an include or evaluate TypeScript.
    known = {
        (r["kind"], r["id"])
        for r in rows
        if r["provider"] == provider and r["environment"] == environment
    }
    missing = set()

    def references(item, keys):
        if isinstance(item, list):
            for child in item:
                yield from references(child, keys)
        elif keys and isinstance(item, dict):
            yield from references(item.get(keys[0]), keys[1:])
        elif not keys and isinstance(item, str):
            yield item.partition("##")[0].strip()

    for key, kind in (
        ("toolIds", "tools"),
        ("model.toolIds", "tools"),
        ("hooks.do.toolId", "tools"),
        ("artifactPlan.structuredOutputIds", "structuredOutputs"),
        ("members.assistantId", "assistants"),
        ("members.assistantDestinations.assistantId", "assistants"),
        ("destinations.assistantId", "assistants"),
        ("evaluations.structuredOutputId", "structuredOutputs"),
        ("assistant_ids", "assistants"),
        ("personalityId", "simulationPersonalities"),
        ("scenarioId", "simulationScenarios"),
        ("simulationIds", "simulations"),
    ):
        for id in references(data, key.split(".")):
            if kind == "simulationPersonalities" and re.fullmatch(
                "a0000000-0000-4000-8000-00000000000[0-9]", id
            ):
                continue
            if id and (kind, id) not in known:
                missing.add(f"{kind}/{id}")
    return sorted(missing)


def _span(source, *path):
    """Locate an object member or array element without re-encoding unrelated metadata."""
    decoder = json.JSONDecoder()
    start = len(source) - len(source.lstrip())
    obj = _json(source)
    end = len(source.rstrip())
    for key in path:
        pos = start + 1
        for name in obj if isinstance(obj, dict) else range(len(obj)):
            while source[pos] in " \t\r\n,":
                pos += 1
            if isinstance(obj, dict):
                _, pos = decoder.raw_decode(source, pos)
                pos = source.index(":", pos) + 1
                while source[pos].isspace():
                    pos += 1
            value, end = decoder.raw_decode(source, pos)
            if name == key:
                obj, start = value, pos
                break
            pos = end
        else:
            raise KeyError(key)
    return obj, start, end


def _append_entry(source, kind, entry):
    if source is None:
        return json.dumps({kind: [entry]}, indent=4, ensure_ascii=False)

    rows, start, end = _span(source, kind)
    if not isinstance(rows, list):
        raise TypeError
    prefix = source[: end - 1].rstrip()
    insertion = json.dumps(entry, ensure_ascii=False)
    if "\n" in source[start:end]:
        newline = "\r\n" if "\r\n" in source else "\n"
        insertion = newline + "        " + insertion
    elif rows:
        insertion = " " + insertion
    return prefix + ("," if rows else "") + insertion + source[len(prefix) :]


def _registration(tree, root, kind, path, data):
    registry = root / (kind + ".json")
    original = tree.read(registry, optional=True, limit=1024000)
    entry = {"config": str(path.relative_to(root))}
    if kind == "tools":
        if data.get("type") not in ("webhook", "client"):
            raise ValueError("Choose webhook or client for the ElevenLabs tool type.")
        entry["type"] = data["type"]
    elif kind == "tests" and isinstance(data.get("type"), str):
        entry["type"] = data["type"]
    try:
        proposed = _append_entry(original, kind, entry)
    except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
        raise ValueError(f"Check the ElevenLabs registry at {registry}.") from None
    return {registry: (original, proposed)}


def _read(definitions, catalog, path):
    row = next((r for r in catalog["resources"] if r["path"] == path), None)
    if not row:
        raise ValueError("Choose a file in the mapped resources.")
    source = definitions.tree.read(Path(path), limit=1024000)
    if row["revision"] != digest(source):
        raise ValueError("Resource changed. Reload before editing.")
    return row, source


def read(workspace, path, edit_revision):
    definitions, catalog = _current(workspace, edit_revision)
    _, source = _read(definitions, catalog, path)
    return {"source": source}


def _current(workspace, revision):
    definitions = workspace.definitions()
    if definitions is None:
        raise ValueError("Review and save studio.config.yml before opening provider files.")
    catalog = definitions.catalog()
    if workspace.edit_revision(catalog) != revision:
        raise ValueError("Workspace changed. Reload the files and review again.")
    return definitions, catalog


def edit(workspace, body):
    definitions, catalog = _current(workspace, body.edit_revision)
    tree = definitions.tree
    target = body.target
    if isinstance(target, str):
        row, original = _read(definitions, catalog, target)
        if row["read_only"]:
            raise ValueError("This resource is read-only.")
        path = Path(target)
        alias, environment, kind = row["provider"], row["environment"], row["kind"]
    else:
        alias, environment, kind = target.provider, target.environment, target.kind
        destination = next(
            (
                d
                for d in catalog["destinations"]
                if (d["provider"], d["environment"], d["kind"]) == (alias, environment, kind)
            ),
            None,
        )
        if not destination or target.extension not in destination["formats"]:
            raise ValueError("Choose a native format and a single mapped directory.")
        path = relative(destination["directory"]) / (target.id + target.extension)
        if definitions.layout.providers[alias].type == "vapi" and vapi_backup(path):
            raise ValueError("Choose an ID without a Vapi backup suffix.")
        if tree.kind(path):
            raise ValueError("Resource already exists. Choose another ID.")
        original = None

    source = body.source
    if original and "\r\n" in original and "\n" not in original.replace("\r\n", ""):
        source = source.replace("\r\n", "\n").replace("\n", "\r\n")
    if source == original:
        raise ValueError("No changes to preview.")
    data = parse_file(path, source)
    changes = {path: (original, source)}
    provider = definitions.layout.providers[alias]
    if provider.type == "elevenlabs":
        if original is None:
            changes.update(_registration(tree, relative(provider.root), kind, path, data))
        elif (
            row.get("registry_type")
            and row["registry_type"] != data.get("type")
            and ("type" in data or "type" in parse_file(path, original))
        ):
            raise ValueError("Keep the registered type or review both files outside Studio.")

    planned = Definitions(PreviewTree(tree, changes), definitions.files[CONFIG]).catalog()
    if not any(
        r["path"] == str(path)
        and r["provider"] == alias
        and r["environment"] == environment
        and r["kind"] == kind
        and r["revision"] == digest(source)
        for r in planned["resources"]
    ):
        raise ValueError("Check that the new path belongs to the selected mapping.")
    revision = digest(
        [
            body.edit_revision,
            planned["mapping_revision"],
            {str(p): pair for p, pair in changes.items()},
        ]
    )
    if isinstance(body, Save):
        if body.preview_revision != revision:
            raise ValueError("Proposed files changed. Preview them again.")
        with tree.edit(changes):
            _current(workspace, workspace.edit_revision(planned))
        return {"path": str(path), "edit_revision": workspace.edit_revision(planned)}
    diff = file_diff(changes)
    for file, (before, after) in changes.items():
        if before and before.endswith(("\n", "\r")) != after.endswith(("\n", "\r")):
            action = "added" if after.endswith(("\n", "\r")) else "removed"
            diff += f"\n{file} · Final newline {action}"
    return {
        "path": str(path),
        "diff": diff.strip("\n") or f"{path} · Line endings changed",
        "preview_revision": revision,
        "missing": missing_references(data, planned["resources"], alias, environment)
        if provider.type == "vapi"
        else [],
    }
