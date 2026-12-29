"""Project split/join and operator-only repository adoption."""

from contextlib import nullcontext
from difflib import unified_diff

from pydantic import Field, ValidationError

from . import checkouts
from .layouts import (
    CONFIG,
    SINGLE,
    STUDIO,
    config,
    destinations,
    discover,
    dump,
    inventory,
    load_yaml,
    mapped,
)
from .schema import Name, Project, Schema, Text, digest, parse
from .worktree import YAML, PreviewTree, Tree, path_key, relative


class Metadata(Schema):
    project: Text
    order: list[Name] = Field(default_factory=list, max_length=100)


def validate(model, data, location):
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        field = ".".join(map(str, error["loc"]))
        raise ValueError(f"Invalid {location} {field}. {error['msg']}") from None


class Definitions:
    def __init__(self, tree, text, *, converting=False):
        self.tree = tree
        self.layout = config(text)
        self.files = {CONFIG: text}
        self.locations = {}
        if "studio" not in self.layout.model_fields_set and tree.kind(SINGLE):
            self.layout.studio.file = str(SINGLE)
        studio = self.layout.studio
        self.root = relative(studio.root)
        self.meta = self.root / "project.yaml"
        self.specs = {kind: studio.paths.get(kind, f"{kind}/") for kind in STUDIO}
        if studio.file:
            self.files[SINGLE] = tree.read(SINGLE)
            self.source = self.files[SINGLE].replace("\r\n", "\n").replace("\r", "\n")
            return
        if tree.kind(SINGLE) and not converting:
            raise ValueError("Choose studio.file: studio.yaml or convert the single-file project.")
        metadata = Metadata(project=self.layout.name)
        if (source := tree.read(self.meta, optional=True)) is not None:
            self.files[self.meta] = source
            metadata = validate(Metadata, load_yaml(source, self.meta), self.meta)
        data = {}
        reserved = {path_key(p) for p in (CONFIG, SINGLE, self.meta)}
        remaining = 1024000
        for kind, spec in self.specs.items():
            values = {}
            data[kind] = values
            for path, _ in mapped(tree, self.root, spec, YAML):
                if path_key(path) in reserved:
                    raise ValueError(f"Overlapping mappings at {path}.")
                if len(self.locations) >= 1000:
                    raise ValueError("Use at most 1,000 Studio files.")
                reserved.add(path_key(path))
                text = tree.read(path, limit=min(remaining, 256000))
                self.files[path] = text
                remaining -= len(text)
                value = load_yaml(text, path)
                if kind == "scenarios":
                    if not isinstance(value, dict) or not isinstance(value.get("id"), str):
                        raise ValueError(f"Expected one scenario with an ID at {path}.")
                    key = value["id"]
                else:
                    key = path.stem
                if key in values:
                    raise ValueError(f"Duplicate {kind} ID {key} at {path}.")
                values[key] = value
                self.locations[kind, key] = path
        scenarios = data["scenarios"]
        order = dict.fromkeys([*metadata.order, *sorted(scenarios)])
        data["scenarios"] = [scenarios[key] for key in order if key in scenarios]
        self.project = validate(
            Project, {"version": 1, "project": metadata.project, **data}, "Studio project"
        )
        # Include comments and paths in the existing source-based revision and approval checks.
        fingerprint = digest({str(path): body for path, body in self.files.items()})
        self.source = f"# Studio files {fingerprint}\n" + dump(
            self.project.model_dump(exclude_none=True, exclude_defaults=True)
        )
        if len(self.source) > 256000:
            raise ValueError("Assembled project exceeds 256,000 characters.")

    def changes(self, proposed):
        if self.layout.studio.file:
            raise ValueError("Convert the single-file project before editing split resources.")
        changes = {}
        deletions = {}
        previous = self.project.model_dump(exclude_none=True, exclude_defaults=True)
        updated = proposed.model_dump(exclude_none=True, exclude_defaults=True)
        for doc in (previous, updated):
            doc["scenarios"] = {s["id"]: s for s in doc["scenarios"]}
        order = list(updated["scenarios"])
        if (updated["project"] != previous["project"] or list(previous["scenarios"]) != order) and (
            self.meta in self.files
            or proposed.project != self.layout.name
            or order != sorted(order)
        ):
            changes[self.meta] = (
                self.files.get(self.meta),
                dump({"project": proposed.project, "order": order}),
            )
        for kind, spec in self.specs.items():
            before, after = previous.get(kind, {}), updated.get(kind, {})
            removed = {self.locations[kind, key] for key in before.keys() - after.keys()}
            for key in sorted(after):
                if digest(before.get(key)) == digest(after[key]):
                    continue
                path = self.locations.get((kind, key))
                if path is None:
                    matches = [p for p in removed if path_key(p.stem) == path_key(key)]
                    if len(matches) > 1:
                        raise ValueError(f"Ambiguous filename for {kind} ID {key}.")
                    if matches:
                        (original,) = matches
                        if kind == "scenarios":
                            path = original
                            removed.remove(path)
                        else:
                            # Only the filename carries this ID. Preserve unchanged YAML.
                            path = original.with_name(key + original.suffix)
                            if digest(before[original.stem]) == digest(after[key]):
                                changes[path] = (None, self.files[original])
                                continue
                    else:
                        if not isinstance(spec, str) or any(c in spec for c in "*?["):
                            raise ValueError(f"Create {key} in a mapped {kind} file and reload.")
                        directory = self.root / relative(spec)
                        if not spec.endswith("/") and self.tree.kind(directory) != "dir":
                            raise ValueError(f"Choose a directory mapping to add {kind}.")
                        path = directory / f"{key}.yaml"
                        if self.tree.kind(path) or path in changes:
                            raise ValueError(f"File already exists at {path}.")
                changes[path] = (self.files.get(path), dump(after[key]))
            for path in sorted(removed):
                for selector in spec if isinstance(spec, list) else [spec]:
                    if self.root / relative(selector, pattern=True) == path:
                        raise ValueError(
                            f"Update the explicit mapping for {path} before deleting it."
                        )
                deletions[path] = (self.files[path], None)
        return deletions | changes

    def catalog(self):
        resources, registries = inventory(self.tree, self.layout, {*self.files, self.meta, SINGLE})
        return {
            "config": self.layout.model_dump(exclude_unset=True),
            "resources": resources,
            "destinations": list(destinations(self.tree, self.layout)),
            "studio": [str(p) for p in self.files if p != CONFIG],
            "revision": digest(self.source),
            "mapping_revision": digest([self.files[CONFIG], self.source, resources, registries]),
        }


def verify_split(tree, proposed):
    result = Definitions(tree, tree.read(CONFIG))
    if result.layout.studio.file or digest(result.project.model_dump()) != digest(
        proposed.model_dump()
    ):
        raise ValueError("The mapped files do not match the proposed project.")
    result.catalog()
    return result.source


def file_diff(changes):
    lines = []
    for path, (old, new) in changes.items():
        before, after = (old or "").splitlines(), (new or "").splitlines()
        if len(before) + len(after) > 4000:
            # Avoid expensive matching while still showing every affected line.
            lines += [
                f"--- {path}",
                f"+++ {path}",
                *("-" + s for s in before),
                *("+" + s for s in after),
            ]
        else:
            lines.extend(
                unified_diff(
                    before,
                    after,
                    str(path) if old is not None else "/dev/null",
                    str(path) if new is not None else "/dev/null",
                    lineterm="",
                )
            )
    return "\n".join(lines)


def inspect_checkout(directory, save=None):
    root = directory.resolve(strict=True)
    with checkouts.exclusive(root) if save is not None else nullcontext():
        checkouts._validate_checkout(root)
        tree = Tree(root, checkouts.identity_of(root))
        existing = tree.read(CONFIG, optional=True)
        text = existing if existing is not None else discover(tree)
        definitions = Definitions(tree, text)
        result = definitions.catalog()
        result["configured"] = existing is not None
        if save is not None:
            if existing is not None:
                raise ValueError(f"{CONFIG} already exists. Edit it directly.")
            if save != result["mapping_revision"]:
                raise ValueError("Mapping changed. Inspect the checkout again before saving.")
            with tree.edit({CONFIG: (None, text)}):
                result["configured"] = True
        return result


def read_checkout(root):
    root = root.resolve(strict=True)
    checkouts._validate_checkout(root)
    tree = Tree(root, checkouts.identity_of(root))
    text = tree.read(CONFIG, optional=True)
    return Definitions(tree, text).source if text is not None else tree.read(SINGLE)


def new_files(tree, project, *, original=None, previous=None, providers=None):
    layout = load_yaml(previous if previous is not None else discover(tree), CONFIG)
    if providers is not None:
        layout["providers"] = providers
    layout.update(name=project.project, studio={"root": "studio"})
    text = dump(layout)
    blank = Definitions(tree, text, converting=original is not None)
    if len(blank.files) != 1:
        raise ValueError("Studio files already exist. Inspect and map the checkout instead.")
    changes = blank.changes(project)
    changes[CONFIG] = (previous, text)
    if original is not None:
        changes[SINGLE] = (original, None)
    verify_split(PreviewTree(tree, changes), project)
    return changes


def split_checkout(directory, apply=None):
    root = directory.resolve(strict=True)
    with checkouts.exclusive(root):
        checkouts._validate_checkout(root)
        tree = Tree(root, checkouts.identity_of(root))
        previous = tree.read(CONFIG, optional=True)
        if previous is not None:
            current = Definitions(tree, previous)
            if not current.layout.studio.file:
                raise ValueError("This workspace already uses split definitions.")
            current.catalog()
        original = tree.read(SINGLE)
        try:
            project = parse(original)
        except Exception:  # noqa: BLE001 - YAML errors may include private source text.
            raise ValueError("Check studio.yaml before converting the project.") from None
        changes = new_files(tree, project, original=original, previous=previous)
        token = digest({str(p): pair for p, pair in changes.items()})
        if apply is not None:
            if token != apply:
                raise ValueError("The project changed. Preview the conversion again.")
            with tree.edit(changes):
                verify_split(Tree(root, tree.identity), project)
        return {"revision": token, "diff": file_diff(changes), "applied": apply is not None}
