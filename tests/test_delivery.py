import json
from copy import deepcopy

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_studio import checkouts
from agent_studio.api import create_app
from agent_studio.layouts import dump
from agent_studio.workspace import init

KEY = "test-credential-not-for-display"
SOURCES = {
    "assistants/desk.md": "---\nname: Desk\nmodel:\n  toolIds: [ticket]\n---\n\nAsk about the receipt.\n",
    "tools/ticket.yml": "type: function\nfunction:\n  name: ticket\n",
    "squads/front.yml": "name: Front\nmembers:\n  - assistantId: desk\n",
}


def git(root, *args):
    return checkouts.git(root, *args).decode().strip()


def commit(root):
    git(root, "add", "-A")
    git(root, "commit", "-qm", "Reviewed resources")
    return git(root, "rev-parse", "HEAD")


def put(root, path, source):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(dump(source) if isinstance(source, dict) else source)
    return file


def settings(root, *, mode="direct"):
    return {
        "version": 1,
        "checkout": str(root),
        "targets": {
            "sandbox": {
                "type": "vapi",
                "provider": "voice",
                "account": "org-a",
                "org": "desk-dev",
                "environment": "dev",
                "mode": mode,
                "branch": "review",
                "key_env": "STUDIO_DELIVERY_LAB",
            }
        },
    }


def setup(tmp_path, monkeypatch, providers):
    root = tmp_path / "agents"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("STUDIO_DELIVERY_LAB", KEY)
    checkouts.initialize(root)
    init(root, split=True, plaintext=True, providers=providers)
    git(root, "config", "user.name", "Test author")
    git(root, "config", "user.email", "studio@example.invalid")
    git(root, "config", "commit.gpgsign", "false")
    git(root, "symbolic-ref", "HEAD", "refs/heads/review")
    return root


def policy(root, data):
    path = put(root.parent, "operator.yml", data)
    path.chmod(0o600)
    return path


def client(root, remote_name=None):
    return TestClient(
        create_app(root, delivery_policy=root.parent / "operator.yml", remote_name=remote_name),
        base_url="http://127.0.0.1",
    )


def post(api, action="compare", **kwargs):
    return api.post("/api/delivery/preview", json={"target": "sandbox", "action": action, **kwargs})


def preview(api, action="deploy", **kwargs):
    response = post(api, action, **kwargs)
    assert response.status_code == 200, response.text
    assert KEY not in response.text
    plan = response.json()
    return {
        "target": "sandbox",
        "action": action,
        **kwargs,
        "preview_revision": plan["preview_revision"],
    }, plan


def apply(api, body, code=200):
    response = api.post("/api/delivery/apply", json=body)
    assert response.status_code == code, response.text
    assert KEY not in response.text
    return response.json()


class Vapi:
    def __init__(self):
        self.org = "org-a"
        self.items = {"/assistant": {"anchor": {"name": "Existing"}}}
        self.writes = []
        self.lost = None
        self.requests = []
        self.failure = None

    def request(self, request):
        assert request.url.host == "api.vapi.ai"
        assert request.headers["Authorization"] == "Bearer " + KEY
        path = request.url.path
        self.requests.append((request.method, path))
        if self.failure:
            return httpx.Response(self.failure, json={"error": KEY})
        from agent_studio.delivery_vapi import ENDPOINT

        name = path if path in ENDPOINT.values() else path.rsplit("/", 1)[0]
        id = None if path == name else path.rsplit("/", 1)[1]
        items = self.items.setdefault(name, {})

        def item(uid):
            return {"id": uid, "orgId": self.org, **items[uid]}

        if request.method == "GET":
            if not id:
                data = [item(uid) for uid in items]
                return httpx.Response(
                    200, json={"results": data} if name == "/structured-output" else data
                )
            if id not in items:
                return httpx.Response(404, json={})
            return httpx.Response(200, json=item(id))
        body = json.loads(request.content)
        self.writes.append((request.method, path, body))
        if request.method == "POST":
            id = "issued-" + str(len(self.writes))
            items[id] = deepcopy(body)
        else:
            assert request.method == "PATCH"
            items[id].update(body)
        if path == self.lost:
            raise httpx.ReadTimeout("sensitive " + KEY)
        return httpx.Response(200, json=item(id))


def install(monkeypatch, provider):
    original = httpx.AsyncClient

    def local(**kwargs):
        return original(transport=httpx.MockTransport(provider.request), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", local)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    root = setup(
        tmp_path,
        monkeypatch,
        {
            "voice": {
                "type": "vapi",
                "environments": {"dev": {"org": "desk-dev"}, "stage": {"org": "desk-stage"}},
            }
        },
    )
    policy(root, settings(root))
    provider = Vapi()
    install(monkeypatch, provider)
    return root, provider


def authored(root):
    for name, text in SOURCES.items():
        put(root, "resources/desk-dev/" + name, text)
    return commit(root)


def test_vapi_review_dependency_apply_and_readback(lab):
    root, provider = lab
    head = authored(root)
    with client(root) as api:
        targets = api.get("/api/delivery").json()
        assert "key_env" not in str(targets) and targets["sandbox"]["account"] == "org-a"
        body, plan = preview(api)
        assert [r["resource"] for r in plan["items"]] == [
            "tools/ticket",
            "assistants/desk",
            "squads/front",
        ]
        assert plan["commit"] == head and plan["account"] == "org-a"
        assert "Ask about the receipt." in plan["items"][1]["diff"]
        assert not provider.writes
        apply(api, {**body, "action": "pull"}, 422)
        body, _ = preview(api)
        apply(api, body)
        assert [path for _, path, _ in provider.writes] == ["/tool", "/assistant", "/squad"]
        assert provider.writes[1][2]["model"]["toolIds"] == ["issued-1"]
        assert provider.writes[2][2]["members"] == [{"assistantId": "issued-2"}]
        assert not git(root, "status", "--porcelain")
        assert post(api, "deploy").status_code == 422
        assert api.get("/api/delivery").json()["sandbox"]["pending"]["commit"] == head
    with client(root) as api:
        body, plan = preview(api, "reconcile")
        assert all(r["operation"] == "verified" for r in plan["items"])
        assert len(plan["files"]) == 2
        apply(api, body)
        state = json.loads((root / "state/desk-dev/state.json").read_text())
        assert state["tools"]["ticket"] == {"uuid": "issued-1", "origin": "pushed"}
        assert json.loads((root / "state/desk-dev/org.json").read_text()) == {"orgId": "org-a"}
        assert not (root / "state/desk-stage").exists()
        assert not api.get("/api/delivery").json()["sandbox"]["pending"]
        commit(root)
        _, report = preview(api)
        assert not report["preview_revision"] and all(
            r["operation"] == "unchanged" for r in report["items"]
        )
        provider.items["/assistant"]["issued-2"]["name"] = "Drift"
        body, report = preview(api)
        assert next(r for r in report["items"] if r["resource"] == "assistants/desk")["drift"]
        provider.items["/assistant"]["issued-2"]["name"] = "Another edit"
        apply(api, body, 422)
        assert len(provider.writes) == 3
        body, _ = preview(api)
        apply(api, body)
        assert provider.writes[-1][:2] == ("PATCH", "/assistant/issued-2")
        apply(api, preview(api, "reconcile")[0])
        assert len(provider.writes) == 4


def test_same_account_separates_environment_baselines_but_blocks_pending_writes(lab):
    root, provider = lab
    data = settings(root)
    data["targets"]["stage"] = {
        **data["targets"]["sandbox"],
        "org": "desk-stage",
        "environment": "stage",
    }
    policy(root, data)
    provider.items["/assistant"] = {}
    for env in ("dev", "stage"):
        provider.items["/assistant"][env] = {"name": "Desk " + env}
        put(root, f"state/desk-{env}/state.json", json.dumps({"assistants": {"desk": env}}))
        # Ignore the assistant registered in the other environment.
        put(root, f"resources/desk-{env}/.vapi-ignore", "assistants/desk-*\n")
    commit(root)
    with client(root) as api:
        for target in ("sandbox", "stage"):
            apply(api, preview(api, "pull", target=target, kind="assistants")[0])
            commit(root)
    with client(root) as api:
        for target, expected in (("sandbox", "dev"), ("stage", "stage")):
            (row,) = preview(api, "compare", target=target)[1]["items"]
            assert row["remote_id"] == expected and not row["drift"]
            assert not preview(api, "deploy", target=target)[1]["preview_revision"]
        provider.items["/assistant"]["dev"]["name"] = "Changed"
        body, report = preview(api)
        assert report["items"][0]["drift"]
        assert not preview(api, "compare", target="stage")[1]["items"][0]["drift"]
        apply(api, body)
        assert post(api, "deploy", target="stage").status_code == 422
        assert provider.writes[0][1] == "/assistant/dev"
        apply(api, preview(api, "reconcile")[0])
        assert not preview(api, "deploy", target="stage")[1]["preview_revision"]


def test_recovery_cannot_follow_a_renamed_mapping_or_git_branch(lab):
    root, provider = lab
    for org in ("desk-dev", "desk-stage"):
        put(root, f"resources/{org}/assistants/desk.yml", {"name": "Desk"})
    commit(root)
    with client(root) as api:
        apply(api, preview(api)[0])
    for changes in ({"environment": "stage", "org": "desk-stage"}, {"branch": "other"}):
        data = settings(root)
        data["targets"]["sandbox"].update(changes)
        policy(root, data)
        if "branch" in changes:
            git(root, "switch", "-qc", "other")
        with client(root) as api:
            assert post(api, "reconcile").status_code == 422
            assert api.get("/api/delivery").json()["sandbox"]["pending"]
    git(root, "switch", "-q", "review")
    policy(root, settings(root))
    with client(root) as api:
        apply(api, preview(api, "reconcile")[0])
        assert (root / "state/desk-dev/state.json").exists()
        assert not (root / "state/desk-stage").exists()
    assert len(provider.writes) == 1


def test_lost_create_and_partial_batch_reconcile_after_restart(lab):
    root, provider = lab
    authored(root)
    provider.lost = "/assistant"
    with client(root) as api:
        body, _ = preview(api)
        assert "reconciliation" in apply(api, body, 422)["detail"]
        assert len(provider.writes) == 2
    with client(root) as api:
        assert post(api, "deploy").status_code == post(api, "pull").status_code == 422
        body, plan = preview(api, "reconcile")
        assert [i["remote_id"] for i in plan["items"]] == ["issued-1", "issued-2"]
        apply(api, body)
        commit(root)
        remaining, plan = preview(api)
        assert [i["resource"] for i in plan["items"] if i["operation"] == "create"] == [
            "squads/front"
        ]
        apply(api, remaining)
        assert len(provider.writes) == 3 and provider.writes[-1][1] == "/squad"


def test_pull_rewrites_logical_ids_and_preserves_legacy_state(lab):
    root, provider = lab
    state = put(
        root,
        ".vapi-state.desk-dev.json",
        json.dumps({"tools": {"ticket": "tool-a"}, "extra": {"keep": True}}),
    )
    put(root, "resources/desk-dev/.vapi-org.json", json.dumps({"orgId": "org-a"}))
    provider.items["/tool"] = {"tool-a": {"type": "function", "function": {"name": "ticket"}}}
    provider.items["/assistant"]["anchor"] = {
        "name": "Desk",
        "model": {
            "toolIds": ["tool-a"],
            "messages": [{"role": "system", "content": "Keep this prompt."}],
        },
    }
    commit(root)
    with client(root) as api:
        body, plan = preview(api, "pull")
        assert any("Keep this prompt." in f["diff"] for f in plan["files"])
        assert not git(root, "status", "--porcelain")
        provider.items["/assistant"]["anchor"]["name"] = "Changed"
        apply(api, body, 422)
        assert not git(root, "status", "--porcelain")
        provider.items["/assistant"]["anchor"]["name"] = "Desk"
        apply(api, preview(api, "pull")[0])
        source = (root / "resources/desk-dev/assistants/desk.md").read_text()
        assert "- ticket" in source and "Keep this prompt." in source and "org-a" not in source
        assert not (root / "state").exists()
        data = json.loads(state.read_text())
        assert data["tools"]["ticket"] == "tool-a" and data["extra"]["keep"]
        assert data["assistants"]["desk"] == {"uuid": "anchor", "origin": "pulled"}
        commit(root)
        assert not preview(api, "deploy")[1]["preview_revision"]
        assert not provider.writes


def test_account_branch_key_policy_and_file_gates(lab, monkeypatch):
    root, provider = lab
    authored(root)
    with client(root) as api:
        provider.org = "org-b"
        assert post(api).status_code == 422
        provider.org = "org-a"
        body, _ = preview(api)
        (root / "pending").write_text("new")
        apply(api, body, 422)
        (root / "pending").unlink()
        git(root, "switch", "-qc", "other")
        assert post(api).status_code == 422
        git(root, "switch", "-q", "review")
        monkeypatch.delenv("STUDIO_DELIVERY_LAB")
        assert post(api).status_code == 422
        monkeypatch.setenv("STUDIO_DELIVERY_LAB", KEY)
        policy(root, settings(root, mode="read"))
        apply(api, body, 422)
    with client(root) as api:
        assert post(api, "deploy").status_code == 422
        assert not preview(api, "compare")[1]["preview_revision"]
    put(root, "state/desk-dev/org.json", json.dumps({"orgId": "org-b"}))
    commit(root)
    with client(root) as api:
        assert post(api).status_code == 422
    assert not provider.writes


@pytest.mark.parametrize(
    "path,content",
    [
        ("assistants/unmapped.yml", "name: Wrong\nmodel: {toolIds: [unknown]}"),
        ("tools/function.ts", "throw new Error('must not run')"),
        ("tools/credential.yml", "name: Secret\nserver: {credentialId: unapproved}"),
        ("tools/inline.yml", "name: Secret\nserver: {headers: {Authorization: secret}}"),
        ("tools/url.yml", "name: Tool\nserver: {url: https://external.invalid}"),
        ("tools/include.yml", "name: Bad\n$include: other"),
    ],
)
def test_reject_unresolved_unsafe_or_executable_content(lab, path, content):
    root, provider = lab
    put(root, "resources/desk-dev/" + path, content)
    commit(root)
    with client(root) as api:
        response = post(api, "deploy")
        assert response.status_code == 422 and content not in response.text
    assert not provider.writes


def test_explicit_policy_and_sanitized_errors(lab):
    root, provider = lab
    authored(root)
    with TestClient(create_app(root), base_url="http://127.0.0.1") as api:
        assert api.get("/api/delivery").json() == {}
        assert post(api).status_code == 422 and not provider.requests
    provider.failure = 403
    with client(root) as api:
        response = post(api)
        assert response.status_code == 422 and KEY not in response.text
    internal = put(root, "operator.yml", settings(root))
    internal.chmod(0o600)
    with pytest.raises(ValueError, match="outside Git"):
        create_app(root, delivery_policy=internal)
    policy(root, settings(root)).chmod(0o644)
    with pytest.raises(ValueError, match="owner-only"):
        client(root)


@pytest.fixture
def ci(lab, monkeypatch):
    root, provider = lab
    bare = root.parent / "ci.git"
    git(root, "init", "--bare", "--template=", str(bare))
    git(root, "remote", "add", "origin", str(bare))
    head = authored(root)
    data = settings(root, mode="ci")
    target = data["targets"]["sandbox"]
    target.pop("key_env")
    target["remote"] = str(bare)
    policy(root, data)
    monkeypatch.delenv("STUDIO_DELIVERY_LAB")
    return root, provider, bare, head


@pytest.mark.parametrize("expired", [0, 180, 600])
def test_ci_handoff_never_uses_a_provider_key(ci, monkeypatch, expired):
    from types import SimpleNamespace

    from agent_studio import delivery, git_remote

    now = 0
    monkeypatch.setattr(delivery, "time", SimpleNamespace(monotonic=lambda: now))
    root, provider, bare, head = ci
    with client(root, "origin") as api:
        for action in ("deploy", "compare", "pull"):
            assert post(api, action).status_code == 422
        body, plan = preview(api, "handoff")
        assert plan["destination"] == str(bare)
        assert plan["items"][0]["operation"] == "push"
        if expired:
            now = 500 if expired == 600 else 0
            original = git_remote._compare
            calls = 0

            def slow(*args):
                nonlocal now, calls
                result = original(*args)
                calls += 1
                if calls == 2:
                    now = expired
                return result

            monkeypatch.setattr(git_remote, "_compare", slow)
            apply(api, body, 422)
            assert calls == 2 and not git(bare, "for-each-ref")
            assert not provider.requests
            return
        apply(api, body)
        assert git(bare, "rev-parse", "review") == head
        apply(api, body, 422)
        assert not provider.requests


@pytest.mark.asyncio
async def test_cancelled_handoff_waits_for_the_worker_and_revokes_push(ci, monkeypatch):
    import asyncio
    import threading

    from agent_studio import delivery, git_remote
    from agent_studio.workspace import Workspace

    root, _, bare, _ = ci
    path = root.parent / "operator.yml"
    workspace = Workspace(root)
    blocked, release, finished = threading.Event(), threading.Event(), threading.Event()
    original = git_remote._compare
    calls = 0

    def slow(*args):
        nonlocal calls
        result = original(*args)
        calls += 1
        if calls == 2:
            blocked.set()
            assert release.wait(5)
            finished.set()
        return result

    try:
        operator = delivery.Delivery(
            workspace,
            path,
            delivery.policy(path, root),
            git_remote.bind(root, "origin"),
            asyncio.Lock(),
        )
        review = await operator.run(delivery.Request(action="handoff", target="sandbox"))
        body = delivery.Confirm(
            action="handoff", target="sandbox", preview_revision=review["preview_revision"]
        )
        monkeypatch.setattr(git_remote, "_compare", slow)
        task = asyncio.create_task(operator.run(body))
        assert await asyncio.to_thread(blocked.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        assert operator.lock.locked()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set() and not operator.lock.locked()
        assert not git(bare, "for-each-ref")
    finally:
        release.set()
        await workspace.stop()


def test_promotion_is_forward_scoped_and_rebinds_without_copying_ids(lab):
    root, provider = lab
    data = settings(root)
    data["targets"]["stage"] = {
        **deepcopy(data["targets"]["sandbox"]),
        "environment": "stage",
        "org": "desk-stage",
        "account": "org-b",
        "key_env": "STUDIO_DELIVERY_STAGE",
        "bindings": {"credentials": {"desk": "stage-secret-id"}},
    }
    policy(root, data)
    put(
        root,
        "promotion.yml",
        {
            "version": 1,
            "orgs": {
                "desk-dev": {},
                "desk-stage": {
                    "bindings": {"credentials": {"default": "omit", "aliases": {"desk": "bind"}}}
                },
            },
            "pipelines": {
                "reviewed": {"orgs": ["desk-dev", "desk-stage"], "resources": ["assistants/*"]}
            },
        },
    )
    for name, source in SOURCES.items():
        put(
            root,
            "resources/desk-dev/" + name,
            source + ("\nserver:\n  credentialId: desk\n" if name.startswith("tools") else ""),
        )
    put(root, "resources/desk-stage/assistants/retired.yml", "name: retired")
    put(root, "resources/desk-stage/squads/keep.yml", "name: unrelated")
    put(
        root, "state/desk-dev/state.json", json.dumps({"tools": {"ticket": {"uuid": "dev-tool-a"}}})
    )
    commit(root)
    with client(root) as api:
        assert post(api, "promote", source="stage", pipeline="reviewed").status_code == 422
        body, plan = preview(api, "promote", source="sandbox", target="stage", pipeline="reviewed")
        assert "dev-tool-a" not in str(plan) and "stage-secret-id" not in str(plan)
        assert len(plan["files"]) == 3
        apply(api, body)
        assert not (root / "resources/desk-stage/assistants/retired.yml").exists()
        assert (root / "resources/desk-stage/squads/keep.yml").read_text() == "name: unrelated"
        assert "credentialId: desk" in (root / "resources/desk-stage/tools/ticket.yml").read_text()
        assert not provider.requests


@pytest.mark.parametrize("lost_link", [False, True])
def test_cyclic_outputs_and_handoff_are_linked_after_assistant_ids(lab, lost_link):
    root, provider = lab
    put(
        root,
        "resources/desk-dev/tools/connect.yml",
        {
            "type": "handoff",
            "function": {"name": "connect"},
            "destinations": [{"type": "assistant", "assistantId": "desk"}],
        },
    )
    put(
        root,
        "resources/desk-dev/structuredOutputs/report.yml",
        {
            "type": "ai",
            "name": "Report",
            "assistant_ids": ["desk"],
        },
    )
    put(
        root,
        "resources/desk-dev/assistants/desk.yml",
        {
            "name": "Desk",
            "model": {"toolIds": ["connect"]},
            "artifactPlan": {"structuredOutputIds": ["report"]},
        },
    )
    commit(root)
    if lost_link:
        provider.lost = "/structured-output/issued-1"
    with client(root) as api:
        body, plan = preview(api)
        assert [r["operation"] for r in plan["items"]] == ["create"] * 3 + [
            "link after creation"
        ] * 2
        apply(api, body, 422 if lost_link else 200)
        assert "assistantIds" not in provider.writes[0][-1]
        assert not provider.writes[1][-1]["destinations"]
        assert provider.writes[3] == (
            "PATCH",
            "/structured-output/issued-1",
            {"assistantIds": ["issued-3"]},
        )
        apply(api, preview(api, "reconcile")[0])
        commit(root)
        if lost_link:
            body, plan = preview(api)
            assert [r["resource"] for r in plan["items"] if r["operation"] != "unchanged"] == [
                "tools/connect"
            ]
            apply(api, body)
            apply(api, preview(api, "reconcile")[0])
        assert provider.items["/tool"]["issued-2"]["destinations"][0]["assistantId"] == "issued-3"
        assert not preview(api)[1]["preview_revision"]


def test_link_existing_name_and_protect_missing_or_replaced_id(lab):
    root, provider = lab
    file = put(root, "resources/desk-dev/assistants/desk.yml", {"name": "Desk"})
    provider.items["/assistant"] = {"existing": {"name": "Desk", "firstMessage": "Welcome"}}
    commit(root)
    with client(root) as api:
        assert post(api, "deploy").status_code == 422
        body, plan = preview(api, "pull", kind="assistants")
        assert any("Linking assistants/desk to existing" in warning for warning in plan["warnings"])
        apply(api, body)
        commit(root)
        assert "Welcome" in file.read_text()
        assert not preview(api)[1]["preview_revision"]
        state = root / "state/desk-dev/state.json"
        state.write_text(state.read_text().replace("existing", "changed"))
        provider.items["/assistant"]["changed"] = provider.items["/assistant"].pop("existing")
        commit(root)
        assert "Changed ID" in post(api, "deploy").text
        body, plan = preview(api, "pull", kind="assistants")
        assert not plan["files"] and plan["items"][0]["drift"]
        assert "already match" in apply(api, body)["message"]
        assert not preview(api)[1]["preview_revision"]
        state.unlink()
        file.write_text("name: New name\n")
        commit(root)
        assert "Changed ID" in post(api, "deploy").text
        assert not provider.writes


def test_delayed_or_replayed_confirmation_never_contacts_provider(lab, monkeypatch):
    from types import SimpleNamespace

    from agent_studio import delivery

    root, provider = lab
    authored(root)
    now = 0
    monkeypatch.setattr(delivery, "time", SimpleNamespace(monotonic=lambda: now))
    with client(root) as api:
        body, _ = preview(api)
        count = len(provider.requests)
        now = 601
        apply(api, body, 422)
        assert len(provider.requests) == count
        body, _ = preview(api)
        apply(api, body)
        count = len(provider.requests)
        apply(api, body, 422)
        assert len(provider.requests) == count
    with client(root) as api:
        apply(api, body, 422)
        assert len(provider.requests) == count


@pytest.mark.parametrize("already_sent", [0, 1])
def test_approval_expires_during_last_provider_check(lab, monkeypatch, already_sent):
    from types import SimpleNamespace

    from agent_studio import delivery, delivery_resources

    root, provider = lab
    authored(root)
    now = 0
    monkeypatch.setattr(delivery, "time", SimpleNamespace(monotonic=lambda: now))
    original = delivery_resources.Resources.candidates

    async def slow(self, ref, payload):
        nonlocal now
        result = await original(self, ref, payload)
        if self.writes and ref in self.writes and len(provider.writes) == already_sent:
            now = 600
        return result

    monkeypatch.setattr(delivery_resources.Resources, "candidates", slow)
    with client(root) as api:
        body, _ = preview(api)
        now = 500
        apply(api, body, 422)
        assert len(provider.writes) == already_sent
        assert bool(api.get("/api/delivery").json()["sandbox"]["pending"]) == bool(already_sent)


def test_provider_patterns_match_separators_and_repeated_stars():
    from agent_studio.delivery_vapi import matches

    assert matches("tools/ticket", ["tools/other", "tools/*tick?t*"])
    assert matches("tools/team/ticket", ["tools/**"])
    assert not matches("tools/team/ticket", ["tools/*", "tools/team?ticket"])
    assert not matches("tools/ticketXyml", ["tools/*.yml"])
    assert not matches("tools/" + "ticket-" * 28, ["tools/" + "*t" * 12 + "z"])
    with pytest.raises(ValueError, match="globs"):
        matches("tools/ticket", ["*" * 13])


def test_ignore_patterns_protect_excluded_definitions_and_references(lab):
    root, provider = lab
    put(root, "resources/desk-dev/.vapi-ignore", "# retained on the provider\ntools/tick?t\n")
    put(root, "resources/desk-dev/tools/ticket.yml", SOURCES["tools/ticket.yml"])
    put(root, "state/desk-dev/state.json", json.dumps({"tools": {"ticket": "kept"}}))
    provider.items["/tool"] = {"kept": {"type": "function", "function": {"name": "ticket"}}}
    commit(root)
    with client(root) as api:
        assert not preview(api)[1]["items"]
        assert not preview(api, "pull", kind="tools")[1]["preview_revision"]
        authored(root)
        assert "Missing dependency" in post(api, "deploy").text
        assert not provider.writes


def test_type_change_and_ambiguous_import_fail_before_mutations(lab):
    root, provider = lab
    put(root, "resources/desk-dev/tools/ticket.yml", SOURCES["tools/ticket.yml"])
    provider.items["/tool"] = {"existing": {"type": "handoff", "function": {"name": "ticket"}}}
    put(root, "state/desk-dev/state.json", json.dumps({"tools": {"ticket": "existing"}}))
    commit(root)
    with client(root) as api:
        assert "cannot change the type" in post(api, "deploy").text
        provider.items["/tool"]["collision"] = {"type": "function", "function": {"name": "ticket"}}
        assert post(api, "pull", kind="tools").status_code == 422
        assert not git(root, "status", "--porcelain")
        assert not provider.writes


def test_ambiguous_create_after_timeout_needs_operator_readback(lab):
    root, provider = lab
    authored(root)
    provider.lost = "/tool"
    with client(root) as api:
        apply(api, preview(api)[0], 422)
        tools = provider.items["/tool"]
        tools["duplicate"] = deepcopy(tools["issued-1"])
        assert "Multiple candidates" in post(api, "reconcile").text
        tools.clear()
        body, plan = preview(api, "reconcile")
        assert plan["items"][0]["operation"] == "no result found"
        tools["late"] = deepcopy(provider.writes[0][2])
        apply(api, body, 422)
        body, plan = preview(api, "reconcile")
        assert plan["items"][0]["remote_id"] == "late"
        apply(api, body)
        assert len(provider.writes) == 1


def test_promotion_cannot_remove_everything_from_an_empty_mapping(lab):
    root, provider = lab
    data = settings(root)
    data["targets"]["stage"] = {
        **data["targets"]["sandbox"],
        "environment": "stage",
        "org": "desk-stage",
        "account": "org-b",
    }
    policy(root, data)
    path = put(root, "resources/desk-stage/assistants/desk.yml", "name: Retain")
    config = {
        "version": 1,
        "orgs": {"desk-dev": {}, "desk-stage": {}},
        "pipelines": {"ship": {"orgs": ["desk-dev", "desk-stage"], "resources": ["assistants/*"]}},
    }
    put(root, "promotion.yml", config)
    commit(root)
    with client(root) as api:
        args = {"source": "sandbox", "target": "stage", "pipeline": "ship"}
        assert "empty promotion" in post(api, "promote", **args).text
        put(root, "state/desk-dev/state.json", json.dumps({"assistants": {"desk": "old"}}))
        commit(root)
        assert preview(api, "promote", **args)[1]["items"][0]["operation"] == "remove local file"
        config["orgs"]["desk-stage"] = {"checks": "review"}
        put(root, "promotion.yml", config)
        commit(root)
        assert post(api, "promote", **args).status_code == 422
        assert path.exists() and not provider.requests


def test_schema_property_names_are_data_and_server_settings_still_need_approval(lab):
    root, provider = lab
    urls = ["https://approved.invalid/a", "https://approved.invalid/b"]
    data = settings(root)
    data["targets"]["sandbox"]["allowed_urls"] = urls
    policy(root, data)
    schema = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "enum": urls, "examples": [urls[0]]},
            "headers": {"type": "object", "properties": {"token": {"type": "string"}}},
            "password": {"type": "string"},
            "toolId": {"type": "string"},
        },
    }
    tool = {"type": "function", "function": {"name": "ticket", "parameters": schema}}
    path = "resources/desk-dev/tools/ticket.yml"
    put(root, path, tool)
    put(
        root,
        "resources/desk-dev/structuredOutputs/report.yml",
        {"type": "ai", "name": "Report", "schema": schema},
    )
    commit(root)
    with client(root) as api:
        apply(api, preview(api)[0])
        (created_tool,) = provider.items["/tool"].values()
        assert created_tool["function"]["parameters"] == schema
        (report,) = provider.items["/structured-output"].values()
        assert report["schema"] == schema
        apply(api, preview(api, "reconcile")[0])
        commit(root)
        assert not preview(api)[1]["preview_revision"]
        for server in (
            {"url": "https://unapproved.invalid"},
            {"headers": {"Authorization": "secret"}},
        ):
            put(root, path, {**tool, "server": server})
            commit(root)
            assert post(api, "deploy").status_code == 422
        for field in (
            {"token": {"type": "string", "default": "inline"}},
            {"password": {"oneOf": [{"const": "inline"}]}},
            {"url": {"type": "string", "examples": [urls[0], "https://unapproved.invalid"]}},
            {"url": {"type": "string", "enum": ["https://unapproved.invalid", urls[1]]}},
            {"metadata": {"default": {"properties": {"headers": {"key": "inline"}}}}},
            {"password": "inline"},
            {"extra": {"server": {"url": "https://unapproved.invalid"}}},
        ):
            schema["properties"] = field
            put(root, path, tool)
            commit(root)
            assert post(api, "deploy").status_code == 422
        assert len(provider.writes) == 2


def test_nested_schema_removal_is_a_change_and_must_be_verified(lab):
    root, provider = lab
    put(
        root,
        "resources/desk-dev/structuredOutputs/report.yml",
        {"type": "ai", "name": "Report", "schema": {"type": "object", "properties": {}}},
    )
    put(root, "state/desk-dev/state.json", json.dumps({"structuredOutputs": {"report": "remote"}}))
    remote = {
        "type": "ai",
        "name": "Report",
        "schema": {"type": "object", "properties": {"old": {"type": "string"}}},
        "newDefault": True,
    }
    provider.items["/structured-output"] = {"remote": deepcopy(remote)}
    commit(root)
    with client(root) as api:
        body, plan = preview(api)
        assert plan["items"][0]["operation"] == "update"
        apply(api, body)
        provider.items["/structured-output"]["remote"]["schema"]["properties"] = {
            "different": {"type": "number"}
        }
        assert "Unexpected result" in post(api, "reconcile").text
        provider.items["/structured-output"]["remote"]["schema"]["properties"] = {}
        apply(api, preview(api, "reconcile")[0])
        commit(root)
        assert not preview(api)[1]["preview_revision"]


def test_global_vapi_personalities_stay_remote_and_foreign_ones_still_fail(lab):
    root, provider = lab
    commit(root)
    stock = "a0000000-0000-4000-8000-000000000001"
    rows = provider.items["/eval/simulation/personality"] = {
        stock: {"name": "Stock", "orgId": None},
        "owned": {"name": "Custom"},
    }
    with client(root) as api:
        body, plan = preview(api, "pull", kind="simulationPersonalities")
        assert [r["remote_id"] for r in plan["items"]] == ["owned"]
        rows[stock]["orgId"] = "another-org"
        apply(api, body, 422)
        assert not git(root, "status", "--porcelain")
        assert not provider.writes


def test_vapi_sends_replacement_for_nested_fields_even_if_others_match(lab):
    root, provider = lab
    put(
        root,
        "resources/desk-dev/assistants/reception.yml",
        {"name": "Desk", "model": {"model": "voice"}},
    )
    put(root, "state/desk-dev/state.json", json.dumps({"assistants": {"reception": "anchor"}}))
    provider.items["/assistant"]["anchor"] = {
        "name": "Desk",
        "model": {"model": "voice", "toolIds": ["old"]},
        "firstMessage": "Preserve",
    }
    commit(root)
    with client(root) as api:
        body, plan = preview(api)
        assert "toolIds" in plan["items"][0]["diff"] and plan["items"][0]["operation"] == "update"
        apply(api, body)
        assert provider.items["/assistant"]["anchor"] == {
            "name": "Desk",
            "model": {"model": "voice"},
            "firstMessage": "Preserve",
        }
        apply(api, preview(api, "reconcile")[0])
        commit(root)
        assert not preview(api)[1]["preview_revision"]


def test_upstream_stock_files_are_read_only_references(lab):
    root, provider = lab
    stock = "a0000000-0000-4000-8000-000000000001"
    put(
        root,
        "resources/desk-dev/simulations/personalities/stock.yml",
        {"name": "Preinstalled", "_platformDefault": True},
    )
    put(
        root,
        "state/desk-dev/state.json",
        json.dumps({"personalities": {"stock": {"uuid": stock, "origin": "pulled"}}}),
    )
    put(
        root,
        "resources/desk-dev/simulations/tests/example.yml",
        {"name": "Example", "personalityId": "stock"},
    )
    provider.items["/eval/simulation/personality"] = {
        stock: {"name": "Preinstalled", "orgId": None}
    }
    commit(root)
    with client(root) as api:
        body, plan = preview(api)
        assert [r["resource"] for r in plan["items"]] == ["simulations/example"]
        apply(api, body)
        assert provider.writes == [
            ("POST", "/eval/simulation", {"name": "Example", "personalityId": stock})
        ]


def test_explicit_review_of_additional_readback_defaults_is_content_bound(lab):
    root, provider = lab
    put(
        root,
        "resources/desk-dev/assistants/desk.yml",
        {"name": "Desk", "model": {"model": "voice"}},
    )
    commit(root)
    with client(root) as api:
        apply(api, preview(api)[0])
        model = provider.items["/assistant"]["issued-1"]["model"]
        model["temperature"] = 0
        body, plan = preview(api, "reconcile")
        assert "temperature" in plan["items"][0]["diff"]
        assert plan["items"][0]["operation"] == "review additional fields"
        apply(api, body)
        commit(root)
        assert not preview(api)[1]["preview_revision"]
        model["temperature"] = 1
        assert preview(api)[1]["items"][0]["drift"]
        assert preview(api)[1]["preview_revision"]


def test_promoting_a_stock_personality_alias_to_a_fresh_org(lab):
    root, provider = lab
    data = settings(root)
    data["targets"]["stage"] = {
        **data["targets"]["sandbox"],
        "environment": "stage",
        "org": "desk-stage",
        "account": "org-b",
    }
    policy(root, data)
    stock = "a0000000-0000-4000-8000-000000000001"
    put(
        root,
        "resources/desk-dev/simulations/personalities/stock.yml",
        {"name": "Platform", "_platformDefault": True},
    )
    put(
        root,
        "state/desk-dev/state.json",
        json.dumps({"personalities": {"stock": {"uuid": stock, "origin": "pulled"}}}),
    )
    put(
        root,
        "resources/desk-dev/simulations/tests/desk.yml",
        {"name": "Desk", "personalityId": "stock"},
    )
    put(
        root,
        "promotion.yml",
        {
            "version": 1,
            "orgs": {"desk-dev": {}, "desk-stage": {}},
            "pipelines": {
                "qa": {"orgs": ["desk-dev", "desk-stage"], "resources": ["simulations/**"]}
            },
        },
    )
    commit(root)
    with client(root) as api:
        body, plan = preview(api, "promote", source="sandbox", target="stage", pipeline="qa")
        assert len(plan["files"]) == 1 and stock in plan["files"][0]["diff"]
        apply(api, body)
        assert stock in (root / "resources/desk-stage/simulations/tests/desk.yml").read_text()
        assert not (root / "resources/desk-stage/simulations/personalities").exists()
        assert not provider.requests
