"""Prepare an owned, forward Vapi promotion as a local Git diff."""

from pathlib import Path

from .delivery import HOSTS
from .delivery_resources import check_data
from .delivery_vapi import Vapi, matches, render, resource, stock_personality, transform
from .layouts import VAPI, load_yaml
from .schema import digest


def promote(destination):
    p = destination.plan
    target = p.target
    origin = p.service.targets.get(p.body.source)
    if (
        not origin
        or not p.body.pipeline
        or origin.type != target.type
        or origin.provider != target.provider
        or origin.account == target.account
    ):
        raise ValueError(
            "Choose separate Vapi accounts in the same provider mapping and a pipeline."
        )
    if p.service.read(digest([origin.type, origin.account])).get("pending"):
        raise ValueError("Reconcile the source organization first.")
    source = Vapi(p, origin)
    file = p.base / "promotion.yml"
    raw = p.source(file)
    if not raw:
        raise ValueError("Commit promotion.yml in the Vapi root before promoting resources.")
    config = load_yaml(raw, file)
    pipeline = config["pipelines"][p.body.pipeline]
    order, patterns = pipeline["orgs"], pipeline["resources"]
    if (
        config["version"] != 1
        or not isinstance(order, list)
        or len(set(order)) != len(order)
        or origin.org not in order
        or target.org not in order
        or order.index(origin.org) >= order.index(target.org)
        or not isinstance(patterns, list)
        or not patterns
    ):
        raise ValueError(
            "Check the forward organization order and owned resources in promotion.yml."
        )
    for name in (origin.org, target.org):
        org = config["orgs"][name] or {}
        if set(org) - {"check", "bindings", "baseUrl"}:
            raise ValueError("Check for unknown promotion organization settings.")
        if org.get("baseUrl", HOSTS["vapi"]).rstrip("/") != HOSTS["vapi"]:
            raise ValueError("The promotion region does not match the supported Vapi destination.")
        if "check" in org:
            raise ValueError("Run gated promotions with the approved Vapi workflow.")
    bindings = (config["orgs"][target.org] or {}).get("bindings", {})

    def owned(ref, row=None):
        kind, name = ref.split("/", 1)
        stem = VAPI[kind] + "/" + name
        suffixes = [Path(row["path"]).suffix] if row else (".md", ".yml", ".yaml", ".ts")
        return matches(stem, patterns) or any(matches(stem + ext, patterns) for ext in suffixes)

    queue = [
        ref for ref, row in source.rows.items() if owned(ref, row) and not destination.ignored(ref)
    ]
    seen = set()

    def resolve(kind, alias):
        name = alias.partition("##")[0].strip()
        if kind in ("credentials", "phoneNumbers"):
            options = bindings.get(kind, {})
            default = options.get("default", "bind" if kind == "credentials" else "omit")
            action = options.get(name, options.get("aliases", {}).get(name, default))
            if action == "omit":
                p.warnings.append(f"Omitting {kind}/{name} from the destination as configured.")
                return None
            if action != "bind" or name not in target.bindings.get(kind, {}):
                raise ValueError(f"Check the destination binding for {kind}/{name}.")
        else:
            dep = kind + "/" + name
            global_id = source.ids.get(dep, name)
            if stock_personality(kind, global_id):
                return global_id
            if dep in source.rows and dep not in seen:
                queue.append(dep)
            elif dep not in source.rows and dep not in destination.ids:
                raise ValueError(f"Check the source and destination for dependency {dep}.")
        return alias

    while queue:
        ref = queue.pop(0)
        if ref in seen:
            continue
        seen.add(ref)
        row = source.rows[ref]
        existing = destination.rows.get(ref)
        if destination.ignored(ref) or row["read_only"] or existing and existing["read_only"]:
            raise ValueError(f"Check excluded or read-only promotion resource {ref}.")
        kind, name = ref.split("/", 1)
        src = Path(row["path"])
        path = Path(existing["path"]) if existing else p.destination(kind, name, src.suffix)
        text = p.source(src)
        data = resource(src, text)
        mapped = transform(data, resolve, reverse=True)
        check_data(mapped, target)
        if src.suffix != path.suffix or digest(data) != digest(mapped):
            text = render(path, mapped)
        p.change(path, text, ref)
        p.items.append(
            {
                "resource": ref,
                "path": str(path),
                "operation": "copy" if path in p.changes else "unchanged",
                "remote_id": destination.ids.get(ref),
            }
        )
    for ref, row in destination.rows.items():
        if ref in seen or ref in source.rows or source.ignored(ref) or not owned(ref, row):
            continue
        if not seen and not any(owned(key) for key in source.ids):
            raise ValueError(
                "Refusing to remove files for an empty promotion without matching source state."
            )
        if row["read_only"]:
            raise ValueError(
                f"Review the read-only destination resource {ref} with the provider tools."
            )
        p.change(Path(row["path"]), None)
        p.items.append({"resource": ref, "path": row["path"], "operation": "remove local file"})
    p.warnings.append(
        "Promotion changes local files only. Review and commit before a separate deployment. Remote deletions require the provider workflow."
    )
