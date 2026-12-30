"""Provider-independent ordering, comparisons and interrupted-write recovery."""

import re

from .delivery import CHANGED, RECOVERY, WEBHOOK_SCHEMAS, formatted, identity, includes, ordered
from .schema import digest
from .workspace_git import patch


def slug(title, remote_id):
    return re.sub("[^a-z0-9]+", "-", title.lower()).strip("-")[:70] or identity(remote_id)


def label(data):
    name = data.get("name") or (data.get("function") or {}).get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Give new resources a unique provider name before creating them.")
    return name.strip()


SCHEMA_MAPS = {"properties", "patternProperties", "definitions", "$defs", "dependentSchemas"}


def check_data(value, target, *, context="provider", property_name=None):
    """Do not export inline authentication or provision an unapproved webhook."""
    if isinstance(value, list):
        for item in value:
            check_data(item, target, context=context, property_name=property_name)
    elif isinstance(value, dict):
        for key, item in value.items():
            # Schema property names belong to the data. Inspect each subschema for settings.
            if (
                context == "schema"
                and key in SCHEMA_MAPS
                and isinstance(item, dict)
                and all(isinstance(child, (dict, bool)) for child in item.values())
            ):
                for name, child in item.items():
                    check_data(child, target, context="schema", property_name=name)
                continue
            # Validate concrete data under its declared name, including each choice.
            if context == "schema" and key in (
                "const",
                "constant_value",
                "default",
                "enum",
                "examples",
                "example",
            ):
                values = item if key in ("enum", "examples") and isinstance(item, list) else [item]
                for literal in values:
                    check_data({property_name or key: literal}, target, context="literal")
                continue
            field = re.sub("[^a-z]", "", key.lower())
            if item and (
                field
                in {
                    "headers",
                    "authorization",
                    "credentials",
                    "password",
                    "apikey",
                    "secret",
                    "token",
                    "accesstoken",
                    "refreshtoken",
                    "shareabletoken",
                    "mtlsauthconnection",
                    "privatekey",
                    "authheaders",
                    "requestheaders",
                    "authconnection",
                    "authresolvedparams",
                    "secretid",
                    "serverurlsecret",
                }
                or field.endswith(("password", "apikey", "clientsecret"))
            ):
                raise ValueError(
                    "Keep authentication outside provider files. Use an account-local binding."
                )
            if (
                item
                and field.endswith("url")
                and (not isinstance(item, str) or item not in target.allowed_urls)
            ):
                raise ValueError(
                    "Review the provider URL and allow it in the trusted delivery policy."
                )
            if field == "include" and key.startswith("$"):
                raise ValueError(
                    "Expand shared blocks with the trusted provider tools before delivery."
                )
            child_context = context
            if context == "provider" and key in ("parameters", "schema"):
                child_context = "schema"
            elif context == "provider" and key == "api_schema" and target.type == "elevenlabs":
                child_context = "webhook"
            elif context == "webhook":
                child_context = "schema" if key in WEBHOOK_SCHEMAS else "provider"
                if key == "path_params_schema":
                    # Path declarations map names directly to schemas.
                    item = {"properties": item}
            check_data(item, target, context=child_context, property_name=property_name)


class Resources:
    def __init__(self, plan):
        self.plan = plan
        self.target = plan.target
        self.rows = {row["kind"] + "/" + row["id"]: row for row in plan.rows}
        self.ids = {}
        self.writes = []
        self.dependencies = {}
        self.data = {}
        self.snapshots = {}
        self.revisions = {}
        self.deferred = {}

    def register(self, ref, remote_id):
        self.ids[ref] = identity(remote_id)

    def observe(self, ref, item, before, after, **fields):
        if before is not None:
            check_data(before, self.target)
        if after is not None:
            check_data(after, self.target)
        baseline = self.plan.baseline.get(ref)
        current = self.ids.get(ref)
        drift = bool(baseline and baseline[:2] != [current, digest(before)])
        self.plan.items.append(
            {
                "resource": ref,
                "remote_id": current,
                "operation": item,
                "drift": drift,
                "dependencies": sorted(self.dependencies.get(ref, [])),
                "diff": patch(
                    ref,
                    formatted(before) if before is not None else None,
                    formatted(after) if after is not None else None,
                ),
                **fields,
            }
        )

    async def candidates(self, ref, payload):
        name = label(payload)
        rows = await self.listing(ref.split("/", 1)[0])
        self.plan.observed["names/" + ref] = sorted(
            (id, title) for id, title in rows.items() if title == name
        )
        return [id for id, title in rows.items() if title == name]

    def proposed(self, ref, before, payload):
        # PATCH leaves unspecified top-level properties alone.
        return (before or {}) | payload

    async def compare(self):
        seen = set()
        # A dependency already bound to an ID can be referenced before its own update.
        graph = {
            ref: {dep for dep in deps if dep not in self.ids}
            for ref, deps in self.dependencies.items()
        }
        for ref in ordered(graph):
            baseline = self.plan.baseline.get(ref)
            if baseline and self.ids.get(ref) != baseline[0] and self.plan.body.action == "deploy":
                raise ValueError(
                    f"Changed ID for {ref}. Review the state and pull the provider version first."
                )
            payload = self.payload(ref, preview=True, initial=ref in self.deferred)
            before = None
            if ref in self.ids:
                before = await self.get(ref)
                self.snapshots[ref] = digest(before)
                self.revisions[ref] = self.plan.observed.get("revision/" + ref)
                self.plan.observed[ref] = self.snapshots[ref]
            else:
                key = (ref.split("/")[0], label(payload))
                if key in seen or await self.candidates(ref, payload):
                    raise ValueError(
                        f"Check existing remote names and pull or link {ref} before creating it."
                    )
                seen.add(key)
            accepted = baseline == [self.ids.get(ref), digest(before), digest(payload)]
            result = self.proposed(ref, before, payload)
            changed = before is None or (not accepted and digest(result) != digest(before))
            operation = ("create" if before is None else "update") if changed else "unchanged"
            if changed:
                self.writes.append(ref)
            self.observe(
                ref,
                operation,
                before,
                result if changed else before,
                path=self.rows[ref]["path"],
            )

        for ref in self.writes:
            if ref not in self.deferred:
                continue
            field = self.deferred[ref]
            before = self.payload(ref, preview=True, initial=True)
            full = self.payload(ref, preview=True)
            self.observe(ref + " · " + field, "link after creation", before, full)

    async def deploy(self):
        p = self.plan
        pending = {"target": p.body.target, "scope": p.scope, "commit": p.commit, "entries": []}
        for ref in self.writes:
            payload = self.payload(ref, preview=False, initial=ref in self.deferred)
            check_data(payload, self.target)
            if ref in self.ids:
                if (
                    digest(await self.get(ref)) != self.snapshots[ref]
                    or self.plan.observed.get("revision/" + ref) != self.revisions[ref]
                ):
                    raise ValueError(CHANGED)
            elif await self.candidates(ref, payload):
                raise ValueError(CHANGED)
            p.recheck()
            # Save intent before the request and the assigned ID as soon as it returns.
            entry = {
                "ref": ref,
                "initial": ref in self.deferred,
                "id": self.ids.get(ref),
                "before": self.snapshots.get(ref),
                "expected": digest(payload),
            }
            pending["entries"].append(entry)
            p.save(pending)
            try:
                remote_id = await self.write(ref, payload)
                self.register(ref, remote_id)
            except (ValueError, KeyError, TypeError, AttributeError):
                raise ValueError(RECOVERY) from None
            entry["id"] = self.ids[ref]
            p.save(pending)
        for entry in pending["entries"]:
            ref = entry["ref"]
            if ref not in self.deferred:
                continue
            field = self.deferred[ref]
            before = await self.get(ref)
            initial = self.payload(ref, preview=False, initial=True)
            if (
                not includes(initial, before)
                or before.get(field) != initial.get(field)
                and before.get(field)
            ):
                raise ValueError(RECOVERY)
            payload = self.payload(ref, preview=False)
            p.recheck()
            entry.update(initial=False, before=digest(before), expected=digest(payload))
            p.save(pending)
            try:
                await self.write(ref, {field: payload[field]})
            except (ValueError, KeyError, TypeError, AttributeError):
                raise ValueError(RECOVERY) from None
        return {
            "message": f"Sent {len(self.writes)} provider change{'s' if len(self.writes) != 1 else ''}. Reconcile the results before retrying or switching branches."
        }

    async def reconcile(self):
        p = self.plan
        for entry in p.pending["entries"]:
            if entry["id"]:
                self.register(entry["ref"], entry["id"])
        for entry in p.pending["entries"]:
            ref = entry["ref"]
            payload = self.payload(ref, preview=False, initial=entry["initial"])
            if entry["expected"] != digest(payload):
                raise ValueError("Restore the original bindings and files before reconciliation.")
            remote_id = entry["id"]
            if not remote_id:
                matches = await self.candidates(ref, payload)
                if len(matches) > 1:
                    raise ValueError(
                        "Multiple candidates match the interrupted create. Resolve the name collision at the provider."
                    )
                if not matches:
                    self.observe(ref, "no result found", None, payload)
                    p.warnings.append(
                        "Check the provider for a late result. Confirming clears the unanswered request without sending it again."
                    )
                    continue
                remote_id = matches[0]
            self.register(ref, remote_id)
            actual = await self.get(ref)
            if digest(self.proposed(ref, actual, payload)) == digest(actual):
                self.link(ref, remote_id, "pushed")
                p.baseline[ref] = [remote_id, digest(actual)]
                self.observe(ref, "verified", actual, actual)
            elif entry["before"] == digest(actual):
                self.link(ref, remote_id, "pushed")
                self.observe(ref, "not applied", actual, payload)
                p.warnings.append(
                    "The original version is still present. Confirming permits a new review. No request is repeated."
                )
            elif includes(payload, actual):
                self.link(ref, remote_id, "pushed")
                self.observe(ref, "review additional fields", payload, actual)
                p.baseline[ref] = [remote_id, digest(actual), digest(payload)]
                p.warnings.append(
                    f"Check the extra provider fields on {ref}. Confirming accepts them for this exact resource and request."
                )
            else:
                raise ValueError(
                    f"Unexpected result for {ref}. Compare and correct the provider record before reconciling."
                )
            p.observed[ref] = digest(actual)
        self.finish()
