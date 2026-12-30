"""Review the ElevenLabs CLI's native agent branches, workspace tools and tests."""

import json
from pathlib import Path

from .delivery import CHANGED, formatted, identity, includes
from .delivery_resources import Resources, check_data, label, slug
from .layouts import ELEVENLABS, dump
from .provider_files import _append_entry, _json, _span, parse_file
from .schema import digest
from .worktree import relative

ENDPOINT = {
    kind: "/v1/convai/" + ("agent-testing" if kind == "tests" else kind) for kind in ELEVENLABS
}
AGENT_FIELDS = {"name", "conversation_config", "platform_settings", "tags", "workflow"}


def unpack(kind, item):
    if kind == "tools":
        return item["tool_config"]
    if kind == "tests":
        return {k: v for k, v in item.items() if k not in ("id", "access_info")}
    return {k: v for k, v in item.items() if k in AGENT_FIELDS and v is not None}


def normalize(kind, data, row):
    data = data.copy()
    if kind == "agents":
        if set(data) - AGENT_FIELDS:
            raise ValueError(
                "Keep agent and branch identity in agents.json. Check the supported agent fields."
            )
        config = data.setdefault("conversation_config", {})
        prompt = (config.get("agent") or {}).get("prompt") or {}
        if "tool_ids" in prompt or "toolIds" in prompt:
            # The API also returns the deprecated expansion, but cannot accept both.
            prompt.pop("tools", None)
    else:
        if kind == "tests":
            if "id" in data and data["id"] != row.get("remote_id"):
                raise ValueError("Check the test ID against tests.json.")
            data = unpack(kind, data)
        if (
            row.get("registry_type")
            and data.setdefault("type", row["registry_type"]) != row["registry_type"]
        ):
            raise ValueError(f"Match the type recorded in {kind}.json.")
        if kind == "tools" and data.get("type") not in ("client", "webhook"):
            raise ValueError("Use an ElevenLabs client or webhook tool.")
    return data


def toml(value):
    # Provider configs contain JSON values. Round-trip the result before offering a save.
    if isinstance(value, dict):
        return (
            "{ "
            + ", ".join(f"{toml(k)} = {toml(v)}" for k, v in value.items() if v is not None)
            + " }"
        )
    if isinstance(value, list):
        return "[" + ", ".join(toml(v) for v in value) + "]"
    if value is None:
        raise ValueError("TOML cannot store null array elements. Use JSON for this resource.")
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def render(path, data):
    ext = path.suffix.lower()
    if ext == ".json":
        return formatted(data)
    if ext == ".toml":
        text = "".join(f"{toml(k)} = {toml(v)}\n" for k, v in data.items() if v is not None)
        if not includes(parse_file(path, text), data):
            raise ValueError("Use JSON to preserve the provider configuration.")
        return text
    return dump(data)


def fill(source, path, key, value):
    """Add an absent identifier or branch without reformatting the rest of the registry."""
    obj, _, end = _span(source, *path)
    if key in obj:
        if obj[key] == value:
            return source
        if obj[key] is not None:
            raise ValueError("A different ID or branch is already registered.")
        _, start, end = _span(source, *path, key)
        return source[:start] + json.dumps(value, ensure_ascii=False) + source[end:]
    prefix = source[: end - 1].rstrip()
    pair = json.dumps({key: value}, ensure_ascii=False)[1:-1]
    return prefix + (", " if obj else "") + pair + source[len(prefix) :]


def attached_tests(agent):
    testing = (agent.get("platform_settings") or {}).get("testing") or {}
    return {item["test_id"] for item in testing.get("attached_tests") or []}


class ElevenLabs(Resources):
    def __init__(self, plan):
        super().__init__(plan)
        body = plan.body
        choice = body.kind
        if body.action == "reconcile":
            choice = plan.pending["entries"][0]["ref"].split("/", 1)[0]
        if (choice and choice not in ELEVENLABS) or (body.action == "deploy" and not choice):
            raise ValueError("Choose agents, tools or tests separately for ElevenLabs deployment.")
        self.kinds = [choice] if choice else list(ELEVENLABS)
        self.branch = self.target.agent_branch
        self.registry = {}
        self.paths = {}
        self.primary = {}
        self.metadata = {}
        self.assigned = {}
        self.test_usage = None
        self.selected = {
            ref: row
            for ref, row in self.rows.items()
            if row["kind"] in self.kinds
            and (row["kind"] != "agents" or row.get("branch") == self.branch)
        }
        for kind in self.kinds:
            source = plan.source(plan.base / (kind + ".json"))
            self.registry[kind] = source
            if source is None:
                continue
            for i, entry in enumerate(_json(source)[kind]):
                item = entry.get("id")
                if kind != "agents" and (entry.get("branches") or entry.get("branch_id")):
                    raise ValueError("Shared tools and tests cannot have agent branches.")
                if item:
                    key = kind, identity(item)
                    if key in self.primary:
                        raise ValueError(f"Resolve duplicate remote IDs in {kind}.json.")
                    self.primary[key] = i
                for branch, definition in [(None, entry), *entry.get("branches", {}).items()]:
                    path = plan.base / relative(definition["config"])
                    self.paths[str(path)] = i
                    bid = definition.get("branch_id")
                    if branch is not None and (not branch or not bid or not item):
                        raise ValueError(
                            "Register each ElevenLabs branch with both an agent and a branch ID."
                        )
                    if bid and (not item or identity(bid) in self.assigned):
                        raise ValueError("Check the unique branch IDs in agents.json.")
                    if bid:
                        self.assigned[bid] = str(path)
        for ref, row in self.selected.items():
            if row.get("remote_id"):
                self.register(ref, row["remote_id"])

    async def pages(self, path, **params):
        seen = set()
        for _ in range(10):
            doc = await self.plan.request("GET", path, params={"page_size": 100, **params})
            yield doc
            if doc["has_more"] is False:
                return
            cursor = doc.get("next_cursor")
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
            params["cursor"] = cursor
        raise ValueError(
            "ElevenLabs returned an incomplete listing. Check access and collection size."
        )

    async def listing(self, kind):
        found = {}
        async for doc in self.pages(ENDPOINT[kind]):
            for item in doc[kind]:
                if kind == "tests" and item.get("type") == "folder":
                    continue
                key = identity(item["agent_id" if kind == "agents" else "id"])
                if key in found:
                    raise ValueError(
                        "Duplicate ID in the ElevenLabs listing. Refresh before continuing."
                    )
                found[key] = label(item["tool_config"] if kind == "tools" else item)
        return found

    async def branches(self, agent):
        found = {}
        for page in range(1, 11):
            doc = await self.plan.request(
                "GET",
                ENDPOINT["agents"] + "/" + agent + "/branches",
                params={"limit": 100, "page": page, "include_archived": "false"},
            )
            for row in doc["results"]:
                key = identity(row["id"])
                if row["agent_id"] != agent or row["is_archived"] or key in found:
                    raise ValueError("Check agent ownership and active branch IDs.")
                found[key] = row["name"]
            total = doc.get("meta", {}).get("total")
            if (total is not None and total == len(found)) or (
                total is None and len(doc["results"]) < 100
            ):
                if not found:
                    raise ValueError("No active branches visible for an ElevenLabs agent.")
                return found
        raise ValueError("Check pagination and visibility of the agent branches.")

    def proposed(self, ref, before, payload):
        if self.rows[ref]["kind"] == "agents":
            return super().proposed(ref, before, payload)
        return payload

    async def affected(self, kind, key):
        found = set()
        if kind == "tools":
            async for doc in self.pages(
                ENDPOINT[kind] + "/" + key + "/dependent-agents", include_branches="true"
            ):
                for item in doc["agents"]:
                    found.add(
                        identity(item["id"])
                        + (" (restricted)" if item.get("type") == "unknown" else "")
                    )
                for item in doc.get("branches", []):
                    found.add(
                        identity(item["agent_id"])
                        + " / "
                        + identity(item["branch_id"])
                        + " ("
                        + item["branch_name"]
                        + ")"
                    )
        else:
            if self.test_usage is None:
                self.test_usage = {}
                for agent in await self.listing("agents"):
                    for bid, name in (await self.branches(agent)).items():
                        item = await self.plan.request(
                            "GET", ENDPOINT["agents"] + "/" + agent, params={"branch_id": bid}
                        )
                        if item["agent_id"] != agent or item.get("branch_id") != bid:
                            raise ValueError(CHANGED)
                        for test_id in attached_tests(item):
                            self.test_usage.setdefault(test_id, set()).add(
                                agent + " / " + bid + " (" + name + ")"
                            )
            found = self.test_usage.get(key, set())
        return sorted(found)

    async def get(self, ref):
        row = self.rows[ref]
        kind = row["kind"]
        key = self.ids[ref]
        branch = row.get("branch_id")
        item = await self.plan.request(
            "GET",
            ENDPOINT[kind] + "/" + key,
            params={"branch_id": identity(branch)} if branch else None,
        )
        if item["agent_id" if kind == "agents" else "id"] != key:
            raise ValueError("ElevenLabs returned a different resource.")
        details = {}
        if kind == "agents":
            current = identity(item["branch_id"])
            main = identity(item["main_branch_id"])
            if branch and branch != current or (not self.branch and current != main):
                raise ValueError("Check the current agent branch and its registered ID.")
            if self.branch and (
                not branch
                or current == main
                or (await self.branches(key)).get(current) != self.branch
            ):
                raise ValueError("Verify the agent branch name, ID and active status.")
            if current in self.assigned and self.assigned[current] != row["path"]:
                raise ValueError("The returned branch belongs to a different file.")
            details = {
                "branch_id": current,
                "agent_branch": self.branch or "main",
                "version_id": identity(item["version_id"]),
            }
        elif self.plan.body.action in ("compare", "deploy"):
            if ref in self.revisions:
                self.test_usage = None
            details = {"impact": await self.affected(kind, key)}
        data = normalize(kind, unpack(kind, item), row)
        self.metadata[ref] = details
        self.plan.observed["revision/" + ref] = digest([details, data])
        return data

    def observe(self, ref, operation, before, after, **kwargs):
        extra = self.metadata.get(ref, {})
        if ref.startswith("agents/"):
            extra.setdefault("agent_branch", self.branch or "main")
        else:
            extra["shared"] = True
        super().observe(ref, operation, before, after, **kwargs, **extra)

    def payload(self, ref, *, preview, initial=False):
        return self.data[ref]

    async def write(self, ref, payload):
        kind = self.rows[ref]["kind"]
        current = self.ids.get(ref)
        path = ENDPOINT[kind]
        params = None
        if current:
            path += "/" + current
            if kind == "agents":
                params = {"branch_id": self.metadata[ref]["branch_id"]}
        elif kind != "tools":
            path += "/create"
        method = "POST" if not current else "PUT" if kind == "tests" else "PATCH"
        if kind == "tools":
            payload = {"tool_config": payload}
        item = await self.plan.request(method, path, data=payload, params=params)
        key = identity(item["agent_id" if kind == "agents" else "id"])
        if (current and current != key) or (
            params and item.get("branch_id") != params["branch_id"]
        ):
            raise ValueError(CHANGED)
        return key

    def link(self, ref, remote_id, origin):
        row = self.rows[ref]
        kind = row["kind"]
        file = row["path"]
        source = self.registry[kind]
        fields = {"config": str(Path(file).relative_to(self.plan.base))}
        if kind == "agents":
            fields["branch_id"] = self.metadata[ref]["branch_id"]
        elif self.data[ref].get("type"):
            fields["type"] = self.data[ref]["type"]
        index = self.paths.get(file)
        if kind == "agents" and self.branch:
            if index is not None:
                return
            index = self.primary[kind, remote_id]
            entry = _json(source)[kind][index]
            if "branches" in entry:
                source = fill(source, (kind, index, "branches"), self.branch, fields)
            else:
                source = fill(source, (kind, index), "branches", {self.branch: fields})
        else:
            fields["id"] = remote_id
            if index is None:
                if (kind, remote_id) in self.primary:
                    raise ValueError("An existing registry ID maps to a different file.")
                source = _append_entry(source, kind, fields)
            else:
                for k, v in fields.items():
                    if k != "config":
                        source = fill(source, (kind, index), k, v)
        self.registry[kind] = source

    def finish(self):
        for kind, text in self.registry.items():
            if text is not None:
                self.plan.change(self.plan.base / (kind + ".json"), text)

    async def import_row(self, kind, key, title):
        ref = next((k for k, v in self.ids.items() if k.startswith(kind + "/") and v == key), None)
        if ref:
            return ref
        if kind == "agents" and self.branch:
            main = next(
                (
                    row
                    for row in self.rows.values()
                    if row["kind"] == "agents"
                    and not row.get("branch")
                    and row.get("remote_id") == key
                ),
                None,
            )
            if not main:
                return None
            ids = [bid for bid, name in (await self.branches(key)).items() if name == self.branch]
            if not ids:
                return None
            if len(ids) != 1 or ids[0] in self.assigned:
                raise ValueError(
                    "Resolve the ambiguous or filtered branch registration before importing."
                )
            branch_id = ids[0]
            name = main["id"] + "." + slug(self.branch, branch_id)
        else:
            if (kind, key) in self.primary:
                # A registry entry outside this environment's paths belongs to another mapping.
                self.plan.warnings.append(
                    f"Skipped {kind}/{key} registered outside this selection."
                )
                return None
            name = slug(title, key)
            branch_id = None
        ref = kind + "/" + name
        if ref in self.rows:
            row = self.rows[ref]
            if ref not in self.selected or ref in self.ids or row["read_only"] or branch_id:
                raise ValueError(f"Resolve the conflicting file for {ref}.")
            path = Path(row["path"])
            if label(parse_file(path, self.plan.source(path))) != title:
                raise ValueError(f"Check the existing name and registration of {ref}.")
            self.plan.warnings.append(
                f"Linking {ref} to {key} by matching the file and name. Verify the ID."
            )
        else:
            path = self.plan.destination(kind, name, ".json")
            self.rows[ref] = {
                "kind": kind,
                "path": str(path),
                "branch_id": branch_id,
                "remote_id": key,
            }
        self.register(ref, key)
        return ref

    async def pull(self):
        p = self.plan
        for kind in self.kinds:
            for key, title in sorted((await self.listing(kind)).items()):
                ref = await self.import_row(kind, key, title)
                if not ref:
                    continue
                row = self.rows[ref]
                if row.get("read_only"):
                    raise ValueError(f"Review the read-only configuration at {row['path']}.")
                path = Path(row["path"])
                actual = await self.get(ref)
                check_data(actual, self.target)
                self.data[ref] = actual
                before = p.source(path)
                if before is None or digest(
                    normalize(kind, parse_file(path, before), row)
                ) != digest(actual):
                    p.change(path, render(path, actual), ref)
                self.observe(
                    ref,
                    "pull" if path in p.changes else "unchanged",
                    actual,
                    actual,
                    path=str(path),
                )
                self.link(ref, key, "pulled")
                p.baseline[ref] = [key, digest(actual)]
        self.finish()
        p.warnings.append(
            "Review config contents, formatting and registry IDs. Local-only files and other agent branches stay in place."
        )
        if (
            self.branch
            and "agents" in self.kinds
            and not any(item["resource"].startswith("agents/") for item in p.items)
        ):
            raise ValueError(
                "Pull the primary agent first and check that the named provider branch exists."
            )

    async def prepare(self):
        p = self.plan
        user = await p.request("GET", "/v1/user")
        if user["workspace_id"] != self.target.account:
            raise ValueError("The ElevenLabs workspace does not match the approved account.")
        if p.body.action == "pull":
            await self.pull()
            return
        for ref, row in self.selected.items():
            if row["read_only"]:
                raise ValueError(f"Review {ref} in a supported native format first.")
            path = Path(row["path"])
            data = normalize(row["kind"], parse_file(path, p.source(path)), row)
            check_data(data, self.target)
            self.data[ref] = data
            self.dependencies[ref] = set()
        if p.body.action == "reconcile":
            if any(e["ref"] not in self.data for e in p.pending["entries"]):
                raise ValueError(
                    "Restore the original agent branch and registry before reconciling."
                )
            await self.reconcile()
            return
        if self.branch and self.kinds == ["agents"] and not self.data:
            raise ValueError("Pull the named agent branch before deploying it.")
        await self.compare()
        if any(ref.startswith(("tools/", "tests/")) for ref in self.data):
            p.warnings.append(
                "Tools and tests are shared across agent versions. Review omitted fields in each replacement and check uses outside this checkout. Test references cover active agents visible to this key."
            )
        if self.writes and p.body.action == "deploy":
            p.warnings.append(
                "Confirming writes to the ElevenLabs workspace. Reconcile the results before any further deployment."
            )
