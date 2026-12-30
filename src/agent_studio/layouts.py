"""Versioned resource mappings. Discovery reads data only, never provider SDKs or scripts."""

import json
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import Field, ValidationError

from .schema import Loader, Name, Schema, Text, digest, unique_fields
from .worktree import DATA, YAML, path_key, relative

CONFIG = Path("studio.config.yml")
SINGLE = Path("studio.yaml")
STUDIO = ("scenarios", "suites", "fixtures", "rubrics", "caller_profiles")
VAPI = {
    "assistants": "assistants",
    "tools": "tools",
    "squads": "squads",
    "structuredOutputs": "structuredOutputs",
    "evals": "evals",
    "simulationPersonalities": "simulations/personalities",
    "simulationScenarios": "simulations/scenarios",
    "simulations": "simulations/tests",
    "simulationSuites": "simulations/suites",
}
ELEVENLABS = {"agents": "agent_configs", "tools": "tool_configs", "tests": "test_configs"}
RETELL = ("agents", "llms", "conversationFlows", "tools", "tests", "evals")
Paths = dict[Name, str | Annotated[list[str], Field(min_length=1, max_length=32)]]


class Environment(Schema):
    org: Name | None = None
    paths: Paths = Field(default_factory=dict)


class Provider(Schema):
    type: Literal[
        "vapi",
        "elevenlabs",
        "retell",
        "livekit",
        "pipecat",
        "deepgram",
        "openai-realtime",
        "custom",
    ]
    root: str = "."
    environments: dict[Name, Environment] = Field(default={"dev": Environment()}, min_length=1)


class Studio(Schema):
    root: str = "studio"
    paths: Paths = Field(default_factory=dict)
    file: Literal["studio.yaml"] | None = None


class Config(Schema):
    version: Literal[1]
    name: Text
    providers: dict[Name, Provider] = Field(default_factory=dict)
    studio: Studio = Studio()


def dump(value):
    return yaml.safe_dump(value, sort_keys=False, allow_unicode=True)


def load_yaml(text, path):
    try:
        return yaml.load(text, Loader)
    except (
        ValueError,
        TypeError,
        RecursionError,
        yaml.YAMLError,
        KeyError,
        AttributeError,
        OverflowError,
    ) as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        raise ValueError(
            f"Invalid YAML in {path}{where}. Check syntax and duplicate keys."
        ) from None


def config(text):
    data = load_yaml(text, CONFIG)
    try:
        parsed = Config.model_validate(data)
    except ValidationError as exc:
        field = ".".join(map(str, exc.errors()[0]["loc"]))
        raise ValueError(f"Invalid {CONFIG} field {field}. Check the workspace guide.") from None
    if type(data["version"]) is not int:
        raise ValueError(f"Use version 1 in {CONFIG}.")
    studio = parsed.studio
    if set(studio.paths) - set(STUDIO):
        raise ValueError("Unknown Studio resource type.")
    if studio.file and (studio.paths or "root" in studio.model_fields_set):
        raise ValueError("Choose studio.file or a directory of split Studio definitions.")
    relative(studio.root)
    for provider in parsed.providers.values():
        relative(provider.root)
        for env in provider.environments.values():
            if provider.type == "vapi" and set(env.paths) - VAPI.keys():
                raise ValueError("Unknown Vapi resource type.")
            if provider.type == "elevenlabs" and set(env.paths) - ELEVENLABS.keys():
                raise ValueError("Unknown ElevenLabs resource type.")
            if env.org and provider.type != "vapi":
                raise ValueError("Use org only for Vapi environments.")
    for paths in [
        studio.paths,
        *(env.paths for p in parsed.providers.values() for env in p.environments.values()),
    ]:
        for spec in paths.values():
            for path in spec if isinstance(spec, list) else [spec]:
                relative(path, pattern=True)
    return parsed


def discover(tree):
    def probe(path):
        # Ignore unrelated markers. Once a layout is selected, its mappings use strict reads.
        try:
            kind = tree.kind(path)
            if kind == "dir":
                with tree.directory(path):
                    return kind
            return kind
        except (OSError, ValueError):
            return None

    providers = {}
    orgs = {}
    resources = Path("resources")
    for org in tree.names(resources) if probe(resources) == "dir" else []:
        try:
            Environment(org=org)
        except ValidationError:
            continue
        folder = resources / org
        if probe(folder) != "dir":
            continue
        if (
            any(
                probe(folder / kind) == "dir"
                for kind in ("assistants", "squads", "structuredOutputs", "simulations")
            )
            or probe(Path("state") / org / "state.json") == "file"
        ):
            orgs[org] = {"org": org}
    if orgs:
        providers["vapi"] = {"type": "vapi", "environments": orgs}
    if probe(Path("agents.json")) == "file" and (
        probe(Path("agent_configs")) == "dir"
        or probe(Path("tools.json")) == "file"
        or probe(Path("tests.json")) == "file"
    ):
        providers["elevenlabs"] = {"type": "elevenlabs"}
    if probe(Path("livekit.toml")) == "file":
        providers["livekit"] = {"type": "livekit"}
    return dump(
        {
            "version": 1,
            "name": "Agent tests",
            "providers": providers,
            "studio": {"file": str(SINGLE)} if tree.kind(SINGLE) else {"root": "studio"},
        }
    )


def mapped(tree, base, spec, extensions):
    for pattern in spec if isinstance(spec, list) else [spec]:
        yield from tree.match(base, pattern, extensions)


def defaults(provider, name, env):
    if provider.type == "vapi":
        return {kind: f"resources/{env.org or name}/{folder}/" for kind, folder in VAPI.items()}
    if provider.type == "elevenlabs":
        return {kind: f"{folder}/" for kind, folder in ELEVENLABS.items()}
    if provider.type == "retell":
        return {kind: f"resources/{name}/{kind}/" for kind in RETELL}
    return {}


def vapi_backup(path):
    return path.suffix.lower() in YAML | {".md"} and path.stem.lower().endswith(
        (".bkp", ".dashboard")
    )


def formats(provider, kind):
    if provider == "elevenlabs":
        return (".json", ".yaml", ".yml", ".toml")
    if provider == "vapi":
        return ((".md",) if kind == "assistants" else ()) + (".yml", ".yaml")
    return ()


def destinations(tree, layout):
    for alias, provider in layout.providers.items():
        for name, env in provider.environments.items():
            for kind, spec in (defaults(provider, name, env) | env.paths).items():
                extensions = formats(provider.type, kind)
                if not extensions or not isinstance(spec, str) or any(c in spec for c in "*?["):
                    continue
                directory = relative(provider.root) / relative(spec)
                if spec.endswith("/") or tree.kind(directory) == "dir":
                    yield {
                        "provider": alias,
                        "environment": name,
                        "kind": kind,
                        "directory": str(directory),
                        "formats": extensions,
                    }


def _registry(root, kind, source):
    path = root / f"{kind}.json"
    try:
        rows = json.loads(source, object_pairs_hook=unique_fields)[kind]
        if not isinstance(rows, list):
            raise TypeError
        by_path = {}
        for entry in rows:
            for branch, reference in [("", entry), *entry.get("branches", {}).items()]:
                file = root / relative(reference["config"])
                if file in {root / f"{name}.json" for name in ELEVENLABS}:
                    raise ValueError
                if file in by_path or file.suffix.lower() not in YAML | {".json", ".toml"}:
                    raise ValueError
                identity = {
                    k: v
                    for k, v in (
                        ("remote_id", entry.get("id")),
                        (
                            "registry_type",
                            entry.get("type") if kind in ("tools", "tests") else None,
                        ),
                        ("branch", branch),
                        ("branch_id", reference.get("branch_id")),
                    )
                    if v
                }
                if not all(isinstance(v, str) and len(v) <= 256 for v in identity.values()):
                    raise ValueError
                by_path[file] = identity
        return by_path
    except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
        raise ValueError(f"Invalid or ambiguous ElevenLabs registry at {path}.") from None


def inventory(tree, layout, reserved):
    seen = {path_key(path) for path in reserved}
    state = tuple(
        path_key(relative(p.root) / "state") + "/"
        for p in layout.providers.values()
        if p.type == "vapi"
    )
    # Explicit path filters can hide a registry entry, but cannot give its file to another owner.
    registries = {}
    versions = {}
    claimed = set()
    remaining = 16000000
    for provider in layout.providers.values():
        if provider.type != "elevenlabs":
            continue
        root = relative(provider.root)
        for kind in ELEVENLABS:
            registry = root / f"{kind}.json"
            if (root, kind) in registries:
                continue
            key = path_key(registry)
            if key in seen or key in claimed:
                raise ValueError(f"Overlapping mappings at {registry}.")
            seen.add(key)
            source = tree.read(registry, optional=True, limit=min(remaining, 1024000))
            registries[root, kind] = {}
            if source is None:
                continue
            remaining -= len(source)
            versions[str(registry)] = digest(source)
            refs = _registry(root, kind, source)
            for path in refs:
                key = path_key(path)
                if key in seen or key in claimed or key.startswith(state):
                    raise ValueError(f"Overlapping mappings at {path}.")
                claimed.add(key)
            registries[root, kind] = refs
    rows = []
    for alias, provider in layout.providers.items():
        root = relative(provider.root)
        if tree.kind(root) != "dir":
            raise ValueError(f"Missing provider directory for {alias}.")
        for name, env in provider.environments.items():
            for kind, spec in (defaults(provider, name, env) | env.paths).items():
                refs = registries[root, kind] if provider.type == "elevenlabs" else {}
                files = list(mapped(tree, root, spec, DATA))
                if provider.type == "vapi":
                    files = [(p, id) for p, id in files if not vapi_backup(p)]
                if (
                    not files
                    and kind in env.paths
                    and not all(
                        p.endswith("/") for p in (spec if isinstance(spec, list) else [spec])
                    )
                ):
                    raise ValueError(f"No {kind} files match the mapping for {alias}/{name}.")
                if refs and kind not in env.paths:
                    paths = {path for path, _ in files}
                    files += [(p, p.stem) for p in refs if p not in paths]
                ids = set()
                for path, id in files:
                    key = path_key(path)
                    if (
                        key in seen
                        or key.startswith(state)
                        or (key in claimed and path not in refs)
                    ):
                        raise ValueError(f"Overlapping mappings at {path}.")
                    if path_key(id) in ids:
                        raise ValueError(f"Ambiguous {kind} ID {id} in {alias}/{name}.")
                    seen.add(key)
                    ids.add(path_key(id))
                    if len(rows) >= 2000:
                        raise ValueError("Map at most 2,000 provider files per checkout.")
                    source = tree.read(path, limit=min(remaining, 1024000))
                    remaining -= len(source)
                    rows.append(
                        {
                            "provider": alias,
                            "type": provider.type,
                            "environment": name,
                            "kind": kind,
                            "id": id,
                            "path": str(path),
                            "revision": digest(source),
                            "read_only": path.suffix.lower() not in formats(provider.type, kind),
                            **refs.get(path, {}),
                        }
                    )
    return rows, versions
