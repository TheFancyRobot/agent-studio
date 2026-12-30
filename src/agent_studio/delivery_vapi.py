"""Vapi GitOps data files. Never import or run code from the checkout."""

import json
import re
from copy import deepcopy
from pathlib import Path

from .delivery import formatted, identity
from .delivery_resources import Resources, check_data, label
from .layouts import VAPI, dump
from .provider_files import parse_file
from .schema import digest, unique_fields
from .worktree import path_key, relative

ENDPOINT = {
    "assistants": "/assistant",
    "tools": "/tool",
    "structuredOutputs": "/structured-output",
    "squads": "/squad",
    "simulationPersonalities": "/eval/simulation/personality",
    "simulationScenarios": "/eval/simulation/scenario",
    "simulations": "/eval/simulation",
    "simulationSuites": "/eval/simulation/suite",
    "evals": "/eval",
}
IMMUTABLE_TYPE = {"tools", "evals", "structuredOutputs"}
SECTION = {"simulationPersonalities": "personalities", "simulationScenarios": "scenarios"}
SERVER = {
    "id",
    "orgId",
    "createdAt",
    "updatedAt",
    "analyticsMetadata",
    "isDeleted",
    "isServerUrlSecretSet",
    "workflowIds",
    "latestVersion",
}
REFERENCES = {
    "toolId": "tools",
    "toolIds": "tools",
    "assistantId": "assistants",
    "assistantIds": "assistants",
    "assistant_ids": "assistants",
    "structuredOutputId": "structuredOutputs",
    "structuredOutputIds": "structuredOutputs",
    "personalityId": "simulationPersonalities",
    "scenarioId": "simulationScenarios",
    "simulationId": "simulations",
    "simulationIds": "simulations",
    "credentialId": "credentials",
    "credentialIds": "credentials",
    "phoneNumberId": "phoneNumbers",
    "phoneNumberIds": "phoneNumbers",
}


def stock_personality(kind, name):
    return kind == "simulationPersonalities" and re.fullmatch(
        "a0000000-0000-4000-8000-00000000000[0-9]", name
    )


def matches(path, patterns):
    for pattern in patterns:
        if (
            not isinstance(pattern, str)
            or not pattern
            or len(pattern) > 200
            or pattern.count("*") > 12
        ):
            raise ValueError("Check the provider resource globs.")
        # Track reachable offsets once per token so repeated stars never backtrack.
        offsets = {0}
        for token in re.findall(r"\*\*|[*?]|[^*?]+", pattern):
            if token in ("*", "**"):
                for i, char in enumerate(path):
                    if i in offsets and (token == "**" or char != "/"):
                        offsets.add(i + 1)
            elif token == "?":
                offsets = {i + 1 for i in offsets if i < len(path) and path[i] != "/"}
            else:
                offsets = {i + len(token) for i in offsets if path.startswith(token, i)}
            if not offsets:
                break
        if len(path) in offsets:
            return True
    return False


def resource(path, source):
    data = parse_file(path, source)
    if path.suffix.lower() == ".md":
        body = re.split(r"(?m)^---\r?$", source, maxsplit=2)[2].strip()
        if re.search(r"(?m)^\s*@include\s+", body):
            raise ValueError(
                "Expand prompt blocks with the trusted provider tools before delivery."
            )
        if body:
            model = data.setdefault("model", {})
            model["messages"] = [{"role": "system", "content": body}] + [
                m for m in model.get("messages", []) if m.get("role") != "system"
            ]
    if "_platformDefault" in data or set(data) & (SERVER - {"latestVersion"}):
        raise ValueError(f"Remove server-managed fields from {path}. Use state for resource IDs.")
    data.pop("latestVersion", None)
    return data


def render(path, data):
    if path.suffix.lower() != ".md":
        return dump(data)
    copy = deepcopy(data)
    model = copy.get("model") or {}
    messages = model.get("messages", [])
    prompt = ""
    if (
        messages
        and messages[0].get("role") == "system"
        and set(messages[0]) == {"role", "content"}
        and isinstance(messages[0]["content"], str)
    ):
        prompt = messages[0]["content"]
        if prompt == prompt.strip():
            if len(messages) > 1:
                model["messages"] = messages[1:]
            else:
                del model["messages"]
        else:
            prompt = ""
    text = "---\n" + dump(copy) + "---\n" + (f"\n{prompt}\n" if prompt else "")
    if digest(resource(path, text)) != digest(data):
        raise ValueError(f"Review the Markdown prompt at {path} manually.")
    return text


def transform(value, resolve, *, reverse=False):
    if isinstance(value, list):
        return [transform(v, resolve, reverse=reverse) for v in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for field, item in value.items():
        key = field
        if field in REFERENCES and item is not None:
            kind = REFERENCES[field]
            if field in ("assistant_ids", "assistantIds"):
                key = "assistant_ids" if reverse else "assistantIds"
            converted = (
                [resolve(kind, v) for v in item] if isinstance(item, list) else resolve(kind, item)
            )
            if isinstance(converted, list):
                converted = [v for v in converted if v is not None]
            if converted is None:
                continue
        elif field in ("parameters", "schema"):
            # User-defined JSON schema properties named toolId are not references.
            converted = item
        else:
            converted = transform(item, resolve, reverse=reverse)
        if key in result:
            raise ValueError("Specify each provider reference once.")
        result[key] = converted
    return result


def slug(title, remote_id):
    return re.sub("[^a-z0-9]+", "-", title.lower()).strip("-")[:70] or identity(remote_id)


class Vapi(Resources):
    def __init__(self, plan, target=None):
        super().__init__(plan)
        if target:
            self.target = target
            plan.mapping(target)
            self.rows = {
                r["kind"] + "/" + r["id"]: r
                for r in plan.catalog["resources"]
                if (r["provider"], r["environment"]) == (target.provider, target.environment)
            }
        org = self.target.org
        base = plan.base
        state = base / "state" / org / "state.json"
        pin = state.with_name("org.json")
        legacy = base / (".vapi-state." + org + ".json")
        old_pin = base / "resources" / org / ".vapi-org.json"
        ignore = old_pin.with_name(".vapi-ignore")
        plan.files.legacy.update([legacy, old_pin, ignore])
        if plan.source(legacy) is not None or plan.source(old_pin) is not None:
            if plan.source(state) is not None or plan.source(pin) is not None:
                raise ValueError("Resolve mixed current and legacy Vapi organization state first.")
            state, pin = legacy, old_pin
        self.state_path, self.pin_path = state, pin
        self.state_text = plan.source(state)
        self.pin_text = plan.source(pin)
        try:
            self.state = (
                {}
                if self.state_text is None
                else json.loads(self.state_text, object_pairs_hook=unique_fields)
            )
            if not isinstance(self.state, dict):
                raise TypeError
            if (
                self.pin_text is not None
                and json.loads(self.pin_text, object_pairs_hook=unique_fields).get("orgId")
                != self.target.account
            ):
                raise ValueError
            for kind in ENDPOINT:
                for name, entry in self.state.get(SECTION.get(kind, kind), {}).items():
                    relative(name)
                    ref = kind + "/" + name
                    self.register(ref, entry if isinstance(entry, str) else entry["uuid"])
            if len(set(self.ids.values())) != len(self.ids):
                raise ValueError
        except (KeyError, AttributeError, TypeError, ValueError):
            raise ValueError(
                "Check the Vapi organization pin and unique state IDs against this account."
            ) from None
        self.ignore = [
            v.strip()
            for v in (plan.source(ignore) or "").splitlines()
            if v.strip() and not v.strip().startswith(("#", "!"))
        ]
        self.rows = {
            ref: row
            for ref, row in self.rows.items()
            if not self.ignored(ref) and not stock_personality(row["kind"], self.ids.get(ref, ""))
        }
        self.pulled = {}

    def ignored(self, ref):
        kind, name = ref.split("/", 1)
        return matches(VAPI[kind] + "/" + name, self.ignore)

    def link(self, ref, remote_id, origin):
        kind, name = ref.split("/", 1)
        entries = self.state.setdefault(SECTION.get(kind, kind), {})
        if name not in entries:
            entries[name] = {"uuid": remote_id, "origin": origin}

    def finish(self):
        if self.pin_text is None:
            self.plan.change(self.pin_path, formatted({"orgId": self.target.account}))
        if self.state_text is None or json.loads(self.state_text) != self.state:
            self.plan.change(self.state_path, formatted(self.state))

    def load(self):
        for ref, row in self.rows.items():
            if row["read_only"]:
                raise ValueError(
                    f"{ref} needs the trusted provider tooling. Studio never evaluates TypeScript."
                )
            path = Path(row["path"])
            data = resource(path, self.plan.source(path))
            check_data(data, self.target)
            self.data[ref] = data
        for ref, data in self.data.items():
            self.dependencies[ref] = set()
            self.payload(ref, preview=True)
            if (
                ref not in self.ids
                and ref.startswith(("tools/", "structuredOutputs/"))
                and any(
                    dep.startswith("assistants/") and dep not in self.ids
                    for dep in self.dependencies[ref]
                )
            ):
                self.deferred[ref] = "destinations" if ref.startswith("tools/") else "assistantIds"
                self.dependencies[ref].clear()
                self.payload(ref, preview=True, initial=True)

    def payload(self, ref, *, preview, initial=False):
        def resolve(kind, item):
            name = item.partition("##")[0].strip()
            if kind in ("credentials", "phoneNumbers"):
                if name not in self.target.bindings.get(kind, {}):
                    raise ValueError(f"Supply an operator binding for {kind} in this account.")
                return identity(self.target.bindings[kind][name])
            if stock_personality(kind, name):
                return name
            dependency = kind + "/" + name
            if self.ignored(dependency) or (
                dependency not in self.data and dependency not in self.ids
            ):
                raise ValueError(f"Missing dependency {dependency} for {ref}.")
            if ref not in self.deferred or initial:
                self.dependencies[ref].add(dependency)
            if dependency in self.ids:
                return self.ids[dependency]
            if preview:
                return "<assigned after creating " + dependency + ">"
            raise ValueError("Finish creating the reviewed dependencies first.")

        data = self.data[ref]
        if initial:
            data = data.copy()
            if ref.startswith("tools/"):
                data["destinations"] = [d for d in data["destinations"] if "assistantId" not in d]
            else:
                data.pop("assistant_ids", None)
                data.pop("assistantIds", None)
        return transform(data, resolve)

    def logical(self, data):
        reverse = {(ref.split("/", 1)[0], id): ref.split("/", 1)[1] for ref, id in self.ids.items()}
        for kind, bindings in self.target.bindings.items():
            reverse.update({(kind, id): key for key, id in bindings.items()})

        def resolve(kind, remote_id):
            if stock_personality(kind, remote_id):
                return remote_id
            if (kind, remote_id) not in reverse:
                raise ValueError(f"Pull the referenced {kind} or supply the account binding first.")
            return reverse[kind, remote_id]

        return transform(data, resolve, reverse=True)

    def verify_item(self, item):
        if item.get("orgId") != self.target.account:
            raise ValueError(
                "Vapi returned a different organization. Verify the delivery key and pin."
            )
        return identity(item["id"])

    async def verify(self):
        for path in ("/assistant", "/tool", "/squad", "/structured-output", "/phone-number"):
            data = await self.plan.request("GET", path, params={"limit": 1})
            rows = data.get("results") if isinstance(data, dict) else data
            if rows:
                self.verify_item(rows[0])
                return
        raise ValueError(
            "No resource verified the organization. Check this key in the Vapi dashboard."
        )

    async def listing(self, kind):
        found = {}
        params = {"limit": 100}
        for _ in range(6):
            data = await self.plan.request("GET", ENDPOINT[kind], params=params)
            rows = data.get("results") if isinstance(data, dict) else data
            if not isinstance(rows, list):
                raise TypeError("Unexpected Vapi listing.")
            previous = len(found)
            for item in rows:
                if stock_personality(kind, item["id"]) and item.get("orgId") is None:
                    continue
                remote_id = self.verify_item(item)
                found[remote_id] = (
                    item.get("name") or (item.get("function") or {}).get("name") or remote_id
                )
            if len(rows) < 100:
                return found
            cursor = min(row["createdAt"] for row in rows)
            if len(found) == previous or params.get("createdAtLe") == cursor:
                raise ValueError(
                    "Vapi returned an incomplete page. Review this account in the dashboard."
                )
            params["createdAtLe"] = cursor
        raise ValueError("Narrow the account before synchronizing a large Vapi collection.")

    async def get(self, ref):
        kind = ref.split("/")[0]
        item = await self.plan.request("GET", ENDPOINT[kind] + "/" + self.ids[ref])
        if self.verify_item(item) != self.ids[ref]:
            raise ValueError("Vapi returned a different resource.")
        if (
            self.plan.body.action == "deploy"
            and kind in IMMUTABLE_TYPE
            and "type" in self.data[ref]
            and item.get("type") != self.data[ref]["type"]
        ):
            raise ValueError(
                f"Vapi cannot change the type of {ref}. Review a new resource instead."
            )
        self.plan.observed["revision/" + ref] = digest(item)
        return {k: v for k, v in item.items() if k not in SERVER}

    async def write(self, ref, payload):
        kind = ref.split("/")[0]
        path = ENDPOINT[kind]
        current = self.ids.get(ref)
        params = None
        if current:
            path += "/" + current
            if kind in IMMUTABLE_TYPE:
                payload = {k: v for k, v in payload.items() if k != "type"}
            if kind == "structuredOutputs":
                params = {"schemaOverride": "true"}
        response = await self.plan.request(
            "PATCH" if current else "POST", path, data=payload, params=params
        )
        remote_id = self.verify_item(response)
        if current and remote_id != current:
            raise ValueError("Unexpected Vapi update result.")
        return remote_id

    async def pull(self):
        p = self.plan
        if p.body.kind and p.body.kind not in ENDPOINT:
            raise ValueError("Choose a Vapi resource kind.")
        reverse = {id: ref for ref, id in self.ids.items()}
        used = {path_key(ref) for ref in self.ids}
        for kind in [p.body.kind] if p.body.kind else ENDPOINT:
            for id, title in sorted((await self.listing(kind)).items()):
                ref = reverse.get(id)
                if ref and not ref.startswith(kind + "/"):
                    raise ValueError("Check the resource type in Vapi state.")
                if ref is None:
                    name = slug(title, id)
                    ref = kind + "/" + name
                    if path_key(ref) in used:
                        raise ValueError(f"Resolve the unmapped Vapi name {ref} before importing.")
                    if ref in self.rows:
                        path = Path(self.rows[ref]["path"])
                        if (
                            self.rows[ref]["read_only"]
                            or label(resource(path, p.source(path))) != title
                        ):
                            raise ValueError(
                                f"Resolve the unmapped Vapi name {ref} before importing."
                            )
                        p.warnings.append(
                            f"Linking {ref} to {id} by matching its file and provider name. Verify the identity."
                        )
                if self.ignored(ref):
                    continue
                used.add(path_key(ref))
                self.register(ref, id)
                self.pulled[ref] = id
        for ref, id in self.pulled.items():
            kind, name = ref.split("/", 1)
            if ref in self.rows:
                row = self.rows[ref]
                if row["read_only"]:
                    raise ValueError(f"Keep {ref} read-only and review the provider file manually.")
                path = Path(row["path"])
            else:
                path = p.destination(kind, name, ".md" if kind == "assistants" else ".yml")
            actual = await self.get(ref)
            data = self.logical(actual)
            before = p.source(path)
            if before is None or digest(resource(path, before)) != digest(data):
                p.change(path, render(path, data), ref)
            self.observe(
                ref, "pull" if path in p.changes else "unchanged", actual, actual, path=str(path)
            )
            self.link(ref, id, "pulled")
            p.baseline[ref] = [id, digest(actual)]
        if self.pulled:
            self.finish()
        p.warnings.append(
            "Pull preserves local-only files. Review formatting, comments, prompts and IDs before saving."
        )

    async def prepare(self):
        action = self.plan.body.action
        if action == "promote":
            from .promotion import promote

            promote(self)
            return
        await self.verify()
        if action == "pull":
            await self.pull()
            return
        self.load()
        if action == "reconcile":
            await self.reconcile()
        else:
            await self.compare()
            if self.writes and action == "deploy":
                self.plan.warnings.append(
                    "Review the remote changes and account. Confirming a deployment makes provider requests. Reconcile results afterward."
                )
