"""Explicit, checkout-bound operator policy and review for provider delivery."""

import asyncio
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Literal

import httpx
from pydantic import Field, ValidationError

from . import checkouts, git_remote
from .definitions import Definitions
from .git_actions import CommitTree, ready
from .layouts import CONFIG, load_yaml
from .providers import bounded_json
from .schema import Name, Schema, digest
from .storage import read_private
from .workspace_git import _blob, checkout, patch
from .worktree import PreviewTree, Tree, relative

WEBHOOK_SCHEMAS = {
    "request_body_schema",
    "response_body_schema",
    "query_params_schema",
    "path_params_schema",
}
REVIEW_TIMEOUT = 180
CHANGED = "The checkout, account, policy or remote result changed. Review a fresh plan."
RECOVERY = "A delivery needs reconciliation. Review the provider result before retrying."
HOSTS = {"vapi": "https://api.vapi.ai", "elevenlabs": "https://api.elevenlabs.io"}


class Destination(Schema):
    type: Literal["vapi", "elevenlabs"]
    provider: Name
    environment: Name
    account: Name
    org: Name | None = None
    agent_branch: str | None = Field(default=None, min_length=1, max_length=256)
    mode: Literal["read", "direct", "ci"] = "read"
    branch: str | None = None
    key_env: str | None = Field(default=None, pattern=r"^STUDIO_DELIVERY_[A-Z0-9_]+$")
    remote: str | None = None
    bindings: dict[Literal["credentials", "phoneNumbers"], dict[Name, Name]] = Field(
        default_factory=dict
    )
    allowed_urls: list[str] = Field(default_factory=list)


class Policy(Schema):
    version: Literal[1]
    checkout: str
    targets: dict[Name, Destination] = Field(min_length=1, max_length=40)


class Request(Schema):
    target: Name
    action: Literal["compare", "deploy", "pull", "promote", "reconcile", "handoff"]
    source: Name | None = None
    pipeline: Name | None = None
    kind: Name | None = None


class Confirm(Request):
    preview_revision: str


def policy(path, root):
    if path is None:
        return {}
    try:
        actual = path.resolve(strict=True)
        if checkouts.repository(actual) or actual.is_relative_to(root):
            raise ValueError
        data = read_private(path, 64001)
        if len(data) > 64000 or actual.stat().st_nlink != 1:
            raise ValueError
        parsed = Policy.model_validate(load_yaml(data.decode(), "delivery policy"))
        if (
            not Path(parsed.checkout).is_absolute()
            or Path(parsed.checkout).resolve(strict=True) != root
        ):
            raise ValueError
        for target in parsed.targets.values():
            if target.type == "vapi" and (not target.org or target.agent_branch):
                raise ValueError
            if target.type == "elevenlabs" and (
                target.org
                or target.bindings
                or (target.agent_branch and not target.agent_branch.isprintable())
            ):
                raise ValueError
            if target.mode != "read" and not target.branch:
                raise ValueError
            if target.mode == "ci":
                if not target.remote or target.key_env:
                    raise ValueError
                git_remote.protocol(target.remote)
            elif not target.key_env or target.remote:
                raise ValueError
        return parsed.targets
    except (OSError, ValueError, TypeError, RuntimeError):
        raise ValueError(
            "Check the owner-only delivery policy, checkout path and account bindings outside Git."
        ) from None


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,255}", value):
        raise ValueError("Check the remote resource ID and account.")
    return value


def formatted(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def includes(expected, actual):
    """Readback can add provider defaults. Authored schema keys must still match exactly."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        return all(
            k in actual
            and (
                digest(v) == digest(actual[k])
                if k in ("parameters", "schema") or k in WEBHOOK_SCHEMAS
                else includes(v, actual[k])
            )
            for k, v in expected.items()
        )
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(
            includes(a, b) for a, b in zip(expected, actual, strict=True)
        )
    return digest(expected) == digest(actual)


def ordered(dependencies):
    remaining = {k: set(d) for k, d in dependencies.items()}
    result = []
    while remaining:
        batch = sorted(k for k, deps in remaining.items() if not deps.intersection(remaining))
        if not batch:
            raise ValueError("Resolve cyclic dependencies before deploying these resources.")
        for key in batch:
            remaining.pop(key)
        result.extend(batch)
    return result


class Files(Tree):
    """Only the adapter may register exact legacy state leaves. Parents stay public."""

    def __init__(self, workspace):
        super().__init__(checkout(workspace), workspace.checkout)
        self.legacy = set()

    def check_file(self, path):
        if path not in self.legacy:
            super().check_file(path)


def committed(tree, path):
    tree.check_spelling(path)
    entry = tree.entries.get(path)
    if entry is None:
        return None
    if entry[0] not in ("100644", "100755"):
        raise ValueError("Use regular, unlinked provider files.")
    return _blob(tree.root, entry[1])


def headers(target, key):
    if target.type == "elevenlabs":
        return {"xi-api-key": key}
    return {"Authorization": "Bearer " + key}


class Plan:
    """One preview, built from the commit again on confirmation. Never retain a provider key."""

    def __init__(self, service, body, target, approved_at):
        self.deadline = time.monotonic() + REVIEW_TIMEOUT
        if approved_at is not None:
            self.deadline = min(self.deadline, approved_at + 600)
        self.service = service
        self.workspace = service.workspace
        self.body = body
        self.target = target
        self.files = Files(self.workspace)
        self.root = self.files.root
        self.state = self.clean()
        self.commit = self.state["commit"]
        self.tree = CommitTree(self.root, self.commit)
        self.definitions = Definitions(self.tree, self.tree.read(CONFIG))
        self.catalog = self.definitions.catalog()
        self.provider, self.env = self.mapping(target)
        self.base = relative(self.provider.root)
        self.rows = [
            row
            for row in self.catalog["resources"]
            if (row["provider"], row["environment"]) == (target.provider, target.environment)
        ]
        self.check_live()
        self.inputs = {}
        self.changes = {}
        self.items = []
        self.warnings = []
        self.observed = {}
        self.expected_paths = {}
        self.key = ""
        self.bucket = digest([target.type, target.account])
        self.record = service.read(self.bucket)
        self.pending = self.record.get("pending")
        # An unfinished write blocks the account. Logical IDs belong to one mapping.
        self.baseline_key = digest([target.provider, target.environment, target.org])
        scope = [self.baseline_key, self.state["branch"]]
        if target.agent_branch:
            scope.append(target.agent_branch)
        self.scope = digest(scope)
        self.previous_baseline = self.record.get("baselines", {}).get(self.baseline_key, {})
        self.baseline = self.previous_baseline.copy()
        if self.pending and body.action != "reconcile":
            raise ValueError(RECOVERY)
        if body.action == "reconcile" and (
            not self.pending
            or self.pending["commit"] != self.commit
            or self.pending["target"] != body.target
            or self.pending.get("scope") != self.scope
        ):
            raise ValueError(
                "Reopen the original target, mapping, branch and commit with a pending delivery."
            )

    def mapping(self, target):
        provider = self.definitions.layout.providers.get(target.provider)
        env = provider.environments.get(target.environment) if provider else None
        if (
            not env
            or provider.type != target.type
            or (target.type == "vapi" and (env.org or target.environment) != target.org)
        ):
            raise ValueError(
                "The mapped provider, environment or organization does not match the delivery policy."
            )
        return provider, env

    def clean(self):
        state = ready(self.workspace, None)
        if not state["commit"] or not state["branch"] or state["files"] or state["hidden"]:
            raise ValueError("Review and commit your checkout on a branch before synchronizing.")
        if self.target.branch and state["branch"] != self.target.branch:
            raise ValueError("Switch to the branch named in the trusted delivery policy.")
        return state

    def check_live(self):
        live = self.workspace.definitions()
        if not live or live.catalog()["mapping_revision"] != self.catalog["mapping_revision"]:
            raise ValueError(
                "The mapped files differ from the commit. Check ignored files and filters."
            )

    def check_approval(self):
        if time.monotonic() >= self.deadline:
            raise ValueError(CHANGED)

    async def exchange(self, body):
        # Cancelling a thread await does not stop Git. Hold the checkout lock until it settles.
        task = asyncio.create_task(
            asyncio.to_thread(
                git_remote.exchange,
                self.workspace,
                self.service.remote,
                body,
                before_push=self.before_push,
            )
        )
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            self.deadline = float("-inf")
            await asyncio.gather(task, return_exceptions=True)
            raise

    def before_push(self):
        if policy(self.service.path, self.root) != self.service.targets:
            raise ValueError(CHANGED)
        self.check_approval()

    def recheck(self):
        self.service.current()
        state = self.clean()
        if state["commit"] != self.commit or state["branch"] != self.state["branch"]:
            raise ValueError(CHANGED)
        self.check_live()
        if any(
            self.files.read(path, optional=True, limit=1024000) != original
            for path, original in self.inputs.items()
        ):
            raise ValueError(CHANGED)
        if self.key and os.getenv(self.target.key_env) != self.key:
            raise ValueError(CHANGED)
        self.check_approval()

    def source(self, path):
        if path in self.inputs:
            return self.inputs[path]
        original = committed(self.tree, path)
        if self.files.read(path, optional=True, limit=1024000) != original:
            raise ValueError("Check ignored or uncommitted provider state before continuing.")
        self.inputs[path] = original
        return original

    def change(self, path, text, ref=None):
        before = self.source(path)
        if before == text:
            return
        if path in self.changes:
            raise ValueError("Two delivery operations address the same file.")
        self.changes[path] = (before, text)
        if ref and text is not None:
            self.expected_paths[str(path)] = ref

    def destination(self, kind, name, extension):
        for row in self.catalog["destinations"]:
            if (row["provider"], row["environment"], row["kind"]) == (
                self.target.provider,
                self.target.environment,
                kind,
            ) and extension in row["formats"]:
                path = relative(row["directory"]) / relative(name + extension)
                if self.source(path) is not None:
                    raise ValueError(f"Choose a unique mapped path for {kind}/{name}.")
                return path
        raise ValueError(f"Map one directory for new {kind} files or register the file first.")

    def validate_files(self):
        if not self.changes:
            return
        proposed = PreviewTree(self.files, self.changes)
        planned = Definitions(proposed, proposed.read(CONFIG)).catalog()
        for path, ref in self.expected_paths.items():
            if not any(
                row["path"] == path
                and row["provider"] == self.target.provider
                and row["environment"] == self.target.environment
                and row["kind"] + "/" + row["id"] == ref
                for row in planned["resources"]
            ):
                raise ValueError(f"Check the mapping and logical ID for {path}.")
        return planned["mapping_revision"]

    def public(self):
        files = [
            {"path": str(path), "diff": patch(str(path), old, new)}
            for path, (old, new) in self.changes.items()
        ]
        result = {
            "commit": self.commit,
            "branch": self.state["branch"],
            "target": self.body.target,
            "account": self.target.account,
            "type": self.target.type,
            "provider": self.target.provider,
            "environment": self.target.environment,
            "agent_branch": self.target.agent_branch,
            "action": self.body.action,
            "items": self.items,
            "files": files,
            "warnings": self.warnings,
            "destination": self.target.remote or HOSTS[self.target.type],
        }
        if len(formatted(result)) > 4_000_000 or (self.key and self.key in formatted(result)):
            raise ValueError("The review is too large or includes private material.")
        return result

    async def request(self, method, path, *, data=None, params=None):
        if method != "GET":
            self.check_approval()
        # Endpoint prefixes are adapter constants. Dynamic path segments pass identity().
        try:
            async with self.client.stream(method, path, json=data, params=params) as response:
                response.raise_for_status()
                return await bounded_json(response, 4_000_000)
        except (httpx.HTTPError, ValueError, TypeError, UnicodeError, RecursionError):
            raise ValueError(
                "Provider request failed. Verify account access, permissions and resource data."
            ) from None

    def save(self, pending):
        self.record.setdefault("baselines", {})[self.baseline_key] = self.baseline
        self.record["pending"] = pending
        self.service.write(self.bucket, self.record)

    def apply_files(self, expected):
        self.recheck()
        with self.files.edit(self.changes):
            if expected and self.workspace.definitions().catalog()["mapping_revision"] != expected:
                raise ValueError(CHANGED)
            if self.body.action in ("reconcile", "pull"):
                self.save(None)
        if self.body.action == "pull" and not self.changes:
            return {
                "message": "Recorded the reviewed provider versions. Local files already match."
            }
        reviewed = f"Reviewed {len(self.items)} resource{'s' if len(self.items) != 1 else ''}."
        action = (
            f"Updated {len(self.changes)} local file{'s' if len(self.changes) != 1 else ''}. Review Git changes."
            if self.changes
            else "No local files changed."
        )
        return {"message": f"{reviewed} {action}"}


class Delivery:
    def __init__(self, workspace, path, targets, remote, lock):
        self.workspace, self.path, self.targets = workspace, path, targets
        self.remote, self.lock = remote, lock
        self.approvals = {}
        if targets:
            with workspace.db:
                workspace.db.execute(
                    "CREATE TABLE IF NOT EXISTS delivery_state(scope TEXT PRIMARY KEY, body TEXT NOT NULL)"
                )

    def read(self, bucket):
        row = self.workspace.db.execute(
            "SELECT body FROM delivery_state WHERE scope=?", (bucket,)
        ).fetchone()
        return json.loads(row[0]) if row else {}

    def write(self, bucket, state):
        with self.workspace.db:
            self.workspace.db.execute(
                "INSERT OR REPLACE INTO delivery_state VALUES(?, ?)", (bucket, json.dumps(state))
            )

    def current(self):
        if policy(self.path, self.workspace.path.parent) != self.targets:
            raise ValueError("Delivery policy changed. Review it and reopen the checkout.")
        result = {}
        for name, target in self.targets.items():
            pending = self.read(digest([target.type, target.account])).get("pending")
            result[name] = {
                **target.model_dump(
                    include={
                        "type",
                        "provider",
                        "environment",
                        "account",
                        "org",
                        "mode",
                        "branch",
                        "agent_branch",
                    }
                ),
                "destination": target.remote or HOSTS[target.type],
                "pending": {"target": pending["target"], "commit": pending["commit"]}
                if pending
                else None,
            }
        return result

    async def run(self, body):
        async with self.lock:
            self.current()
            target = self.targets.get(body.target)
            if target is None:
                raise ValueError("Open with a trusted delivery policy for this destination.")
            if body.action == "deploy" and target.mode != "direct":
                raise ValueError("Direct deployment is disabled for this destination.")
            if body.action == "handoff" and (
                target.mode != "ci" or not self.remote or self.remote["url"] != target.remote
            ):
                raise ValueError("Reopen with the Git remote approved for this CI destination.")
            if target.mode == "ci" and body.action not in ("handoff", "promote"):
                raise ValueError("This destination permits CI handoff only.")
            if body.action == "promote" and target.type != "vapi":
                raise ValueError("Choose Vapi destinations for promotion.")
            if bool(body.source or body.pipeline) != (body.action == "promote") or (
                body.kind
                and body.action != "pull"
                and not (target.type == "elevenlabs" and body.action in ("compare", "deploy"))
            ):
                raise ValueError("Choose inputs for this delivery action.")
            try:
                async with asyncio.timeout(REVIEW_TIMEOUT):
                    return await self._review(body, target)
            except TimeoutError:
                if body.action == "handoff":
                    raise ValueError(
                        "Git handoff timed out. Check the remote branch before retrying."
                    ) from None
                raise ValueError(
                    "Delivery timed out. Check for pending provider results before retrying."
                ) from None
            except (
                ValidationError,
                KeyError,
                TypeError,
                AttributeError,
                IndexError,
                OverflowError,
                RecursionError,
            ):
                raise ValueError(
                    "Check the provider format and the reviewed destination."
                ) from None

    async def _review(self, body, target):
        from .delivery_elevenlabs import ElevenLabs
        from .delivery_vapi import Vapi

        request = body.model_dump(exclude={"preview_revision"})
        approval = None
        if isinstance(body, Confirm):
            approval = self.approvals.pop(body.target, None)
            if (
                not approval
                or approval[0] != body.preview_revision
                or approval[1] != request
                or time.monotonic() - approval[2] >= 600
            ):
                raise ValueError(CHANGED)
        plan = Plan(self, body, target, approval[2] if approval else None)
        if body.action not in ("handoff", "promote"):
            plan.key = os.getenv(target.key_env, "")
            if (
                not plan.key.strip()
                or plan.key != plan.key.strip()
                or not plan.key.isascii()
                or not plan.key.isprintable()
            ):
                raise ValueError("Supply the dedicated delivery key in the operator environment.")
        async with httpx.AsyncClient(
            base_url=HOSTS[target.type],
            headers={"Accept-Encoding": "identity", **headers(target, plan.key)},
            trust_env=False,
            follow_redirects=False,
            timeout=15,
        ) as plan.client:
            if body.action == "handoff":
                result = await plan.exchange(git_remote.Fetch(revision=plan.state["revision"]))
                if result["action"] != "push":
                    raise ValueError(
                        "A CI handoff needs a new branch or commits ahead of the remote."
                    )
                plan.items.append(
                    {
                        "resource": self.remote["name"] + "/" + plan.state["branch"],
                        "operation": "push",
                        "diff": "\n".join(result["paths"]),
                        "remote_id": result["remote"],
                    }
                )
                plan.warnings.append(
                    "The CI workflow may deploy this commit. Studio stops at the Git push."
                )
            else:
                adapter = Vapi(plan) if target.type == "vapi" else ElevenLabs(plan)
                await adapter.prepare()
            plan.recheck()
            expected = plan.validate_files()
            record_pull = body.action == "pull" and plan.baseline != plan.previous_baseline
            if record_pull and not plan.changes:
                plan.warnings.append(
                    "Files already match. Confirm to record the reviewed IDs and provider versions in private history."
                )
            public = plan.public()
            token = digest(
                [
                    self.workspace.preview_session,
                    request,
                    public,
                    plan.observed,
                    plan.key,
                    plan.record,
                    {str(k): v for k, v in plan.changes.items()},
                ]
            )
            if not isinstance(body, Confirm):
                confirmable = body.action != "compare" and (
                    bool(plan.changes)
                    or body.action in ("reconcile", "handoff")
                    or record_pull
                    or body.action == "deploy"
                    and bool(adapter.writes)
                )
                revision = secrets.token_hex(32) if confirmable else None
                if revision:
                    self.approvals[body.target] = (revision, request, time.monotonic(), token)
                return {**public, "preview_revision": revision}
            if token != approval[3]:
                raise ValueError(CHANGED)
            if body.action == "handoff":
                await plan.exchange(
                    git_remote.Transfer(
                        action="push",
                        revision=result["revision"],
                        preview_revision=result["preview_revision"],
                    )
                )
                return {
                    "message": "Pushed the reviewed commit for CI. Check deployment on the Git host."
                }
            if body.action == "deploy":
                return await adapter.deploy()
            return plan.apply_files(expected)
