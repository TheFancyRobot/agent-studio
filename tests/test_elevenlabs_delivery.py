import json
from copy import deepcopy

import httpx
import pytest
from test_delivery import (
    KEY,
    apply,
    client,
    commit,
    git,
    install,
    policy,
    post,
    preview,
    put,
    settings,
    setup,
)

from agent_studio.delivery_elevenlabs import ENDPOINT

AGENT = {
    "name": "Reception",
    "conversation_config": {"agent": {"prompt": {"prompt": "Welcome", "tool_ids": ["tool_one"]}}},
    "platform_settings": {"testing": {"attached_tests": [{"test_id": "test_one"}]}},
}
TOOL = {"type": "client", "name": "ticket", "description": "Get status"}
TEST = {"type": "llm", "name": "Greeting", "success_condition": "Says hello"}


def configuration(root, branch=None, mode="direct"):
    config = settings(root, mode=mode)
    target = config["targets"]["sandbox"]
    target.pop("org")
    target.update(type="elevenlabs", agent_branch=branch)
    return config


def project(tmp_path, monkeypatch):
    root = setup(tmp_path, monkeypatch, {"voice": {"type": "elevenlabs"}})
    policy(root, configuration(root))
    return root


def authored(root):
    put(
        root,
        "agents.json",
        json.dumps(
            {
                "agents": [
                    {
                        "config": "agent_configs/reception.json",
                        "id": "agent_one",
                        "branch_id": "primary",
                        "branches": {
                            "beta": {"branch_id": "preview", "config": "other/reception.beta.yml"}
                        },
                    }
                ]
            }
        ),
    )
    put(
        root,
        "tools.json",
        json.dumps(
            {"tools": [{"config": "tool_configs/ticket.json", "id": "tool_one", "type": "client"}]}
        ),
    )
    put(
        root,
        "tests.json",
        json.dumps(
            {"tests": [{"config": "test_configs/greeting.toml", "id": "test_one", "type": "llm"}]}
        ),
    )
    put(root, "agent_configs/reception.json", json.dumps(AGENT))
    put(root, "other/reception.beta.yml", {**AGENT, "name": "Beta edit"})
    put(
        root,
        "tool_configs/ticket.json",
        json.dumps({"name": "ticket", "description": "Read order status"}),
    )
    put(
        root,
        "test_configs/greeting.toml",
        'name = "Greeting"\nsuccess_condition = "Welcomes caller"\n',
    )
    return commit(root)


class Provider:
    def __init__(self):
        self.workspace = "org-a"
        self.resources = {
            "agents": {
                "agent_one": {
                    "primary": deepcopy(AGENT),
                    "preview": {**deepcopy(AGENT), "name": "Beta"},
                }
            },
            "tools": {"tool_one": deepcopy(TOOL)},
            "tests": {"test_one": deepcopy(TEST)},
        }
        self.folders = {}
        self.folder_summary = None
        self.omit_metadata = ()
        self.branch_names = {"primary": "main", "preview": "beta"}
        self.main = {"agent_one": "primary"}
        self.version = "version_A"
        self.impact = [{"id": "agent_one", "name": "Reception", "type": "available"}]
        self.writes = []
        self.requests = []
        self.lost = False
        self.override = None
        self.more = False

    def request(self, request):
        assert request.url.host == "api.elevenlabs.io" and request.url.scheme == "https"
        assert request.headers["xi-api-key"] == KEY and "authorization" not in request.headers
        path = request.url.path
        params = request.url.params
        self.requests.append((request.method, path, dict(params)))

        def ok(body):
            return httpx.Response(200, json=body)

        if path == "/v1/user":
            return ok(
                {
                    "workspace_id": self.workspace,
                    "email": "private@example.invalid",
                    "xi_api_key_preview": KEY,
                }
            )
        kind = next(k for k in ENDPOINT if path.startswith(ENDPOINT[k]))
        items = self.resources[kind]
        slug = path.removeprefix(ENDPOINT[kind]).strip("/")
        key, _, extra = slug.partition("/")

        def item(key):
            if kind == "agents":
                bid = params.get("branch_id", self.main[key])
                result = {
                    "agent_id": key,
                    "branch_id": self.override or bid,
                    "main_branch_id": self.main[key],
                    "version_id": self.version,
                    **items[key][bid],
                }
                for prop in self.omit_metadata:
                    result.pop(prop)
                return result
            if kind == "tools":
                return {"id": key, "tool_config": items[key], "usage_stats": {"calls": 1}}
            return {
                "id": key,
                **items[key],
                "access_info": {"owner_email": "private@example.invalid"},
            }

        if request.method == "GET":
            if not key:
                return ok(
                    {
                        kind: [
                            {
                                **item(k),
                                **(
                                    self.folder_summary
                                    if self.folder_summary is not None
                                    else {"folder_parent_id": self.folders.get(k)}
                                ),
                            }
                            if kind == "tests"
                            else item(k)
                            for k in items
                        ],
                        "has_more": self.more,
                        "next_cursor": "same" if self.more else None,
                    }
                )
            if kind == "tests" and key == "folders":
                if extra not in self.folders.values():
                    return httpx.Response(404)
                return ok({"id": extra, "folder_path": [{"id": extra}]})
            if key not in items:
                return httpx.Response(404, json={"error": KEY})
            if extra == "branches":
                return ok(
                    {
                        "results": [
                            {
                                "agent_id": key,
                                "id": b,
                                "name": self.branch_names[b],
                                "is_archived": False,
                            }
                            for b in items[key]
                        ],
                        "meta": {"total": len(items[key])},
                    }
                )
            if extra == "dependent-agents":
                assert params["include_branches"] == "true"
                return ok(
                    {
                        "agents": self.impact,
                        "branches": [
                            {"agent_id": "agent_one", "branch_id": "preview", "branch_name": "beta"}
                        ],
                        "has_more": False,
                    }
                )
            if kind == "agents":
                assert params["include_procedure_generated_workflow_elements"] == "false"
            return ok(item(key))
        body = json.loads(request.content)
        self.writes.append((request.method, path, dict(params), deepcopy(body)))
        if kind == "tools":
            body = body["tool_config"]
        if request.method == "POST":
            assert key == ("" if kind == "tools" else "create")
            key = "generated_" + kind
            if kind == "agents":
                self.main[key] = "generated_main"
                self.branch_names["generated_main"] = "main"
                items[key] = {"generated_main": body}
            else:
                items[key] = body
            response = (
                item(key) if kind == "tools" else {"agent_id" if kind == "agents" else "id": key}
            )
        else:
            assert request.method == ("PUT" if kind == "tests" else "PATCH")
            if kind == "agents":
                assert params["include_procedure_generated_workflow_elements"] == "false"
                assert "procedures" in body
                agent = items[key][params["branch_id"]]
                if "platform_settings" in body:
                    agent.setdefault("platform_settings", {}).update(body.pop("platform_settings"))
                agent.update(body)
                self.version = "version_B"
            else:
                if kind == "tests":
                    self.folders[key] = body.pop("parent_folder_id", None)
                items[key] = body
            response = item(key)
        if self.lost:
            raise httpx.ReadTimeout("private " + KEY)
        return ok(response)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    root = project(tmp_path, monkeypatch)
    provider = Provider()
    install(monkeypatch, provider)
    return root, provider


def test_named_branch_review_rechecks_version_then_updates_only_selected_agent(lab):
    root, provider = lab
    head = authored(root)
    policy(root, configuration(root, "beta"))
    with client(root) as api:
        assert post(api, "deploy").status_code == 422
        body, plan = preview(api, kind="agents")
        assert plan["commit"] == head and len(plan["items"]) == 1
        assert any("draft" in message and "discard" in message for message in plan["warnings"])
        item = plan["items"][0]
        assert (item["resource"], item["agent_branch"], item["branch_id"], item["version_id"]) == (
            "agents/reception.beta",
            "beta",
            "preview",
            "version_A",
        )
        provider.version = "outside"
        apply(api, body, 422)
        assert not provider.writes
        provider.omit_metadata = ("version_id",)
        assert post(api, "pull", kind="agents").status_code == 422
        assert post(api, "deploy", kind="agents").status_code == 422
        provider.omit_metadata = ()
        provider.override = "primary"
        assert post(api, kind="agents").status_code == 422
        provider.override = None
        provider.branch_names["preview"] = "renamed"
        assert post(api, kind="agents").status_code == 422
        provider.branch_names["preview"] = "beta"
        apply(api, preview(api, kind="agents")[0])
        assert provider.writes[0][:3] == (
            "PATCH",
            "/v1/convai/agents/agent_one",
            {"branch_id": "preview", "include_procedure_generated_workflow_elements": "false"},
        )
        assert provider.resources["agents"]["agent_one"]["primary"] == AGENT
        assert provider.resources["agents"]["agent_one"]["preview"]["name"] == "Beta edit"
        body, plan = preview(api, "reconcile")
        assert plan["items"][0]["version_id"] == "version_B" and not plan["files"]
        apply(api, body)
        assert not preview(api, kind="agents")[1]["preview_revision"]
        assert not git(root, "status", "--porcelain")


@pytest.mark.parametrize("kind", ["tools", "tests"])
def test_shared_impact_changes_block_confirmation_without_touching_agent_versions(lab, kind):
    root, provider = lab
    authored(root)
    with client(root) as api:
        body, plan = preview(api, kind=kind)
        item = plan["items"][0]
        assert item["shared"] and "agent_one / preview (beta)" in item["impact"]
        assert "private@example.invalid" not in str(plan)
        if kind == "tools":
            provider.impact.append({"type": "unknown", "id": "redacted"})
        else:
            provider.resources["agents"]["agent_one"]["preview"]["platform_settings"] = {}
        apply(api, body, 422)
        assert not provider.writes
        body, plan = preview(api, kind=kind)
        if kind == "tools":
            assert "redacted (restricted)" in plan["items"][0]["impact"]
        else:
            assert plan["items"][0]["impact"] == ["agent_one / primary (main)"]
        apply(api, body)
        assert len(provider.writes) == 1
        if kind == "tools":
            assert provider.writes[0] == (
                "PATCH",
                "/v1/convai/tools/tool_one",
                {},
                {"tool_config": {**TOOL, "description": "Read order status"}},
            )
        else:
            assert provider.writes[0] == (
                "PUT",
                "/v1/convai/agent-testing/test_one",
                {},
                {**TEST, "success_condition": "Welcomes caller"},
            )
        apply(api, preview(api, "reconcile")[0])
        assert provider.version == "version_A"
        assert not preview(api, kind=kind)[1]["preview_revision"]


def test_import_all_and_attach_a_named_branch_without_overwriting_main(lab):
    root, provider = lab
    commit(root)
    with client(root) as api:
        body, plan = preview(api, "pull")
        assert len(plan["files"]) == 6
        assert "private@example.invalid" not in str(plan)
        assert not git(root, "status", "--porcelain")
        apply(api, body)
        registry = root / "agents.json"
        assert json.loads(registry.read_text()) == {
            "agents": [
                {
                    "id": "agent_one",
                    "config": "agent_configs/reception.json",
                    "branch_id": "primary",
                }
            ]
        }
        assert json.loads((root / "tool_configs/ticket.json").read_text()) == TOOL
        assert json.loads((root / "test_configs/greeting.json").read_text()) == TEST
        main = (root / "agent_configs/reception.json").read_text()
        assert json.loads(main) == AGENT
        commit(root)
        assert all(r["operation"] == "unchanged" for r in preview(api, "compare")[1]["items"])
        assert not preview(api, "pull")[1]["preview_revision"]
    policy(root, configuration(root, "beta"))
    with client(root) as api:
        body, plan = preview(api, "pull", kind="agents")
        assert len(plan["files"]) == 2
        assert plan["items"][0]["branch_id"] == "preview"
        apply(api, body)
        entry = json.loads(registry.read_text())["agents"][0]
        assert entry["branches"] == {
            "beta": {"branch_id": "preview", "config": "agent_configs/reception.beta.json"}
        }
        assert (root / "agent_configs/reception.json").read_text() == main
        commit(root)
        assert not preview(api, kind="agents")[1]["preview_revision"]
        assert not provider.writes


def test_primary_import_without_version_metadata_stays_read_only(lab):
    root, provider = lab
    commit(root)
    provider.omit_metadata = ("branch_id", "main_branch_id", "version_id")
    with client(root) as api:
        body, plan = preview(api, "pull", kind="agents")
        assert any("version" in w for w in plan["warnings"])
        apply(api, body)
        (entry,) = json.loads((root / "agents.json").read_text())["agents"]
        assert entry == {"id": "agent_one", "config": "agent_configs/reception.json"}
        path = root / entry["config"]
        assert json.loads(path.read_text()) == AGENT
        put(root, entry["config"], json.dumps({**AGENT, "name": "Local edit"}))
        commit(root)
        assert preview(api, "compare", kind="agents")[1]["items"][0]["operation"] == "update"
        for omitted in (provider.omit_metadata, ("version_id",), ("main_branch_id",)):
            provider.omit_metadata = omitted
            response = post(api, "deploy", kind="agents")
            assert response.status_code == 422 and "version" in response.text
        assert not provider.writes


def test_impact_includes_test_folder_ancestors_and_rechecks_them(lab, monkeypatch):
    root, provider = lab
    authored(root)
    provider.folder_summary = {
        "folder_parent_id": "inside",
        "folder_path": [{"id": "outside"}, {"id": "inside"}],
    }
    agents = provider.resources["agents"]["agent_one"]
    agents["preview"]["platform_settings"] = {
        "testing": {"attached_tests": [{"test_id": "outside"}]}
    }
    agents["primary"]["platform_settings"]["testing"]["attached_tests"].append(
        {"test_id": "inside"}
    )
    from agent_studio.delivery import Plan

    original = Plan.request

    async def move(plan, method, path, **kwargs):
        if path == ENDPOINT["tests"] and sum(p == path for _, p, _ in provider.requests) == 2:
            provider.folder_summary["folder_path"][0]["id"] = "elsewhere"
        return await original(plan, method, path, **kwargs)

    monkeypatch.setattr(Plan, "request", move)
    with client(root) as api:
        body, plan = preview(api, kind="tests")
        assert plan["items"][0]["impact"] == [
            "agent_one / preview (beta)",
            "agent_one / primary (main)",
        ]
        apply(api, body, 422)
        assert not provider.writes and not api.get("/api/delivery").json()["sandbox"]["pending"]
        body, plan = preview(api, kind="tests")
        assert plan["items"][0]["impact"] == ["agent_one / primary (main)"]
        apply(api, body)
        assert provider.folders["test_one"] == "inside"


def test_update_existing_toml_and_preserve_registry_metadata(lab):
    import tomllib

    root, provider = lab
    authored(root)
    registry = root / "tests.json"
    before = registry.read_bytes()
    provider.resources["tests"]["test_one"]["chat_history"] = [
        {"role": "user", "message": 'Quote " and\nnewline'}
    ]
    with client(root) as api:
        body, plan = preview(api, "pull", kind="tests")
        assert [f["path"] for f in plan["files"]] == ["test_configs/greeting.toml"]
        apply(api, body)
        data = tomllib.loads((root / "test_configs/greeting.toml").read_text())
        assert data == provider.resources["tests"]["test_one"]
        assert before == registry.read_bytes()
        commit(root)
        assert not preview(api, kind="tests")[1]["preview_revision"]


@pytest.mark.parametrize(
    "kind,folder,data",
    [
        ("agents", "agent_configs", {"name": "Create", "conversation_config": {}}),
        ("tools", "tool_configs", {"name": "create", "type": "client"}),
        ("tests", "test_configs", {"name": "Create", "type": "llm"}),
    ],
)
def test_lost_response_is_bound_to_the_same_workspace_and_registry(lab, kind, folder, data):
    root, provider = lab
    put(root, f"{folder}/fresh.json", json.dumps(data))
    original = (
        '{"metadata": {"precision":0.1234567890123456789012345},\r\n"'
        + kind
        + '":[{"config":"'
        + folder
        + '/fresh.json","id":null,"metadata":{"x":1.0000000000000011}}]}\r\n'
    )
    registry = put(root, kind + ".json", original)
    commit(root)
    provider.lost = True
    with client(root) as api:
        body, _ = preview(api, kind=kind)
        apply(api, body, 422)
        assert len(provider.writes) == 1
        assert post(api, "deploy", kind=kind).status_code == 422
        assert registry.read_bytes() == original.encode()
    with client(root) as api:
        provider.workspace = "org-b"
        assert post(api, "reconcile").status_code == 422
        provider.workspace = "org-a"
        body, plan = preview(api, "reconcile")
        assert plan["items"][0]["remote_id"] == "generated_" + kind
        apply(api, body)
        raw = registry.read_bytes()
        assert (
            b"0.1234567890123456789012345" in raw
            and b"1.0000000000000011" in raw
            and b"\r\n" in raw
        )
        entry = json.loads(raw)[kind][0]
        assert entry["id"] == "generated_" + kind
        if kind == "agents":
            assert entry["branch_id"] == "generated_main"
        else:
            assert entry["type"] == data["type"]
        commit(root)
        assert not preview(api, kind=kind)[1]["preview_revision"] and len(provider.writes) == 1


def test_denied_identity_scope_and_sensitive_content(lab):
    root, provider = lab
    authored(root)
    with client(root) as api:
        provider.workspace = "org-other"
        assert post(api, "pull").status_code == 422
        assert provider.requests == [("GET", "/v1/user", {})]
        provider.workspace = "org-a"
        for action, kind in [
            ("deploy", None),
            ("deploy", "everything"),
            ("promote", "agents"),
            ("handoff", None),
        ]:
            assert post(api, action, kind=kind).status_code == 422
        provider.more = True
        assert post(api, "pull").status_code == 422
        provider.more = False
        for data in [
            {"api_schema": {"url": "https://denied.invalid"}},
            {"secret_id": "my-credential"},
            {"request_headers": {"X-Key": "my-credential"}},
            {"type": "webhook"},
        ]:
            put(root, "tool_configs/ticket.json", json.dumps({**TOOL, **data}))
            commit(root)
            response = post(api, "deploy", kind="tools")
            assert response.status_code == 422 and "my-credential" not in response.text
        assert not provider.writes


def test_registry_path_conflict_and_missing_branch_cannot_retarget_main(lab):
    root, provider = lab
    authored(root)
    policy(root, configuration(root, "unmapped"))
    with client(root) as api:
        for action in ["pull", "deploy"]:
            assert post(api, action, kind="agents").status_code == 422
    policy(root, configuration(root, "beta"))
    reg = root / "agents.json"
    for value in (None, "primary", "missing"):
        registry = json.loads(reg.read_text())
        registry["agents"][0]["branches"]["beta"]["branch_id"] = value
        reg.write_text(json.dumps(registry))
        commit(root)
        with client(root) as api:
            assert post(api, "deploy", kind="agents").status_code == 422
    assert not provider.writes


def test_elevenlabs_ci_policy_never_uses_the_api(lab, monkeypatch):
    root, provider = lab
    remote = root.parent / "ci.git"
    git(root, "init", "--bare", "--template=", str(remote))
    git(root, "remote", "add", "origin", str(remote))
    head = authored(root)
    config = configuration(root, mode="ci")
    target = config["targets"]["sandbox"]
    target.pop("key_env")
    target["remote"] = str(remote)
    policy(root, config)
    monkeypatch.delenv("STUDIO_DELIVERY_LAB")
    with client(root, "origin") as api:
        assert post(api, "deploy", kind="tools").status_code == 422
        apply(api, preview(api, "handoff")[0])
        assert git(remote, "rev-parse", "review") == head and not provider.requests


def test_reconciliation_rejects_a_policy_redirect_to_another_agent_branch(lab):
    root, provider = lab
    authored(root)
    policy(root, configuration(root, "beta"))
    with client(root) as api:
        apply(api, preview(api, kind="agents")[0])
    policy(root, configuration(root))
    with client(root) as api:
        assert post(api, "reconcile").status_code == 422
    policy(root, configuration(root, "beta"))
    with client(root) as api:
        apply(api, preview(api, "reconcile")[0])
        assert not api.get("/api/delivery").json()["sandbox"]["pending"]
    assert len(provider.writes) == 1


def test_shared_test_put_previews_dropped_fields_even_when_all_authored_values_match(lab):
    root, provider = lab
    authored(root)
    provider.resources["tests"]["test_one"].update(
        success_condition="Welcomes caller", success_examples=["Removed"]
    )
    with client(root) as api:
        body, plan = preview(api, kind="tests")
        assert "Removed" in plan["items"][0]["diff"]
        assert plan["items"][0]["operation"] == "update"
        apply(api, body)
        apply(api, preview(api, "reconcile")[0])
        assert not preview(api, kind="tests")[1]["preview_revision"]


def test_recheck_tool_impact_again_immediately_before_write(lab, monkeypatch):
    root, provider = lab
    authored(root)
    from agent_studio.delivery import Plan

    original = Plan.request

    async def race(plan, method, path, **kwargs):
        if (
            path.endswith("dependent-agents")
            and sum(1 for _, p, _ in provider.requests if p.endswith("dependent-agents")) == 2
        ):
            provider.impact.append({"id": "new_agent"})
        return await original(plan, method, path, **kwargs)

    monkeypatch.setattr(Plan, "request", race)
    with client(root) as api:
        apply(api, preview(api, kind="tools")[0], 422)
        assert not provider.writes and not api.get("/api/delivery").json()["sandbox"]["pending"]


@pytest.mark.parametrize("location", ["provider", "file", "registry"])
@pytest.mark.parametrize(
    "auth",
    [
        {"shareable_token": "fixture-access"},
        {"mtls_auth_connection": {"env_var_label": "fixture-access"}},
    ],
)
def test_auth_never_enters_a_pull_diff_or_write(lab, auth, location):
    root, provider = lab
    authored(root)
    if location == "provider":
        provider.resources["agents"]["agent_one"]["primary"]["platform_settings"]["auth"] = auth
    else:
        path = "agent_configs/reception.json" if location == "file" else "agents.json"
        data = json.loads((root / path).read_text())
        if location == "file":
            data["platform_settings"]["auth"] = auth
        else:
            data["extra"] = auth
        put(root, path, json.dumps(data))
        commit(root)
    with client(root) as api:
        for action in ("pull", "compare", "deploy"):
            response = post(api, action, kind="agents")
            assert response.status_code == 422 and "fixture-access" not in response.text
        assert not provider.writes and not git(root, "status", "--porcelain")


def test_tool_schema_declarations_do_not_export_assigned_credentials(lab):
    root, provider = lab
    authored(root)
    declaration = {"type": "string"}
    provider.resources["tools"]["tool_one"]["parameters"] = {
        "type": "object",
        "properties": {"shareable_token": declaration},
        "required": ["shareable_token"],
    }
    with client(root) as api:
        body, _ = preview(api, "pull", kind="tools")
        declaration["constant_value"] = "fixture-access"
        apply(api, body, 422)
        for action in ("pull", "compare", "deploy"):
            response = post(api, action, kind="tools")
            assert response.status_code == 422 and "fixture-access" not in response.text
        parameters = provider.resources["tools"]["tool_one"]["parameters"]
        parameters["required"] = ["data"]
        parameters["properties"] = {
            "data": {
                "type": "object",
                "constant_value": {"properties": {"shareable_token": {"key": "fixture-access"}}},
            }
        }
        response = post(api, "pull", kind="tools")
        assert response.status_code == 422 and "fixture-access" not in response.text
        assert not provider.writes and not git(root, "status", "--porcelain")


@pytest.mark.parametrize(
    "field",
    [
        "request_body_schema",
        "response_body_schema",
        "query_params_schema",
        "path_params_schema",
    ],
)
def test_webhook_schema_names_round_trip_separately_from_assigned_urls(lab, field):
    root, provider = lab
    authored(root)
    endpoint = "https://example.invalid/" + ("{url}" if field == "path_params_schema" else "index")
    config = configuration(root)
    config["targets"]["sandbox"]["allowed_urls"] = [endpoint]
    policy(root, config)
    put(
        root,
        "tools.json",
        json.dumps(
            {"tools": [{"config": "tool_configs/ticket.json", "id": "tool_one", "type": "webhook"}]}
        ),
    )
    param = {"type": "string", "description": "A page"}
    fields = {"url": param}
    schema = fields if field == "path_params_schema" else {"properties": fields}
    if field in ("request_body_schema", "response_body_schema"):
        schema["type"] = "object"
    tool = {
        **TOOL,
        "type": "webhook",
        "api_schema": {"method": "POST", "url": endpoint, field: schema},
    }
    provider.resources["tools"]["tool_one"] = tool
    file = "tool_configs/ticket.json"
    put(root, file, json.dumps({**tool, "description": "Old description"}))
    commit(root)
    with client(root) as api:
        apply(api, preview(api, "pull", kind="tools")[0])
        assert json.loads((root / file).read_text()) == tool
        commit(root)
        assert preview(api, "compare", kind="tools")[1]["items"][0]["operation"] == "unchanged"
        for key, value in (
            ("constant_value", "unlisted"),
            ("default", "unlisted"),
            ("enum", [endpoint, "unlisted"]),
        ):
            param[key] = value
            assert post(api, "pull", kind="tools").status_code == 422
            del param[key]
        assert not provider.writes
        updated = {**tool, "description": "Updated description"}
        if field != "path_params_schema":
            fields["property_kind"] = {"type": "array", "items": {"type": "string"}}
        if field in ("request_body_schema", "response_body_schema"):
            fields["lookup"] = {
                "type": "object",
                "additional_properties": {"type": "array", "items": {"type": "string"}},
            }
        authored_tool = deepcopy(updated)
        native = authored_tool["api_schema"][field]
        if field != "path_params_schema":
            native["properties"]["property_kind"]["property_kind"] = "array"
        if field in ("request_body_schema", "response_body_schema"):
            native["property_kind"] = "object"
            native["properties"]["lookup"]["additional_properties"]["property_kind"] = "array"
        put(root, file, json.dumps(authored_tool))
        commit(root)
        apply(api, preview(api, kind="tools")[0])
        provider.resources["tools"]["tool_one"] = deepcopy(updated)
        remote = provider.resources["tools"]["tool_one"]["api_schema"][field]
        remote_fields = remote if field == "path_params_schema" else remote["properties"]
        remote_fields["extra"] = {"type": "string"}
        assert "Unexpected result" in post(api, "reconcile").text
        del remote_fields["extra"]
        apply(api, preview(api, "reconcile")[0])
        assert provider.writes[0][3] == {"tool_config": updated}
        assert not preview(api, kind="tools")[1]["preview_revision"]
        assert not preview(api, "pull", kind="tools")[1]["files"]
        assert json.loads((root / file).read_text()) == authored_tool


def test_client_schema_keeps_literal_property_kind_and_rejects_conflicting_type(lab):
    root, provider = lab
    authored(root)
    parameters = {
        "type": "object",
        "property_kind": "array",
        "properties": {
            "context": {"type": "object", "constant_value": {"property_kind": "fixture"}}
        },
    }
    file = "tool_configs/ticket.json"
    put(root, file, json.dumps({**TOOL, "parameters": parameters}))
    commit(root)
    with client(root) as api:
        assert post(api, "deploy", kind="tools").status_code == 422
        assert not provider.writes
        parameters["property_kind"] = "object"
        put(root, file, json.dumps({**TOOL, "parameters": parameters}))
        commit(root)
        apply(api, preview(api, kind="tools")[0])
        del parameters["property_kind"]
        assert provider.writes[0][3]["tool_config"]["parameters"] == parameters
        apply(api, preview(api, "reconcile")[0])


def test_agent_patch_preserves_approved_procedure_versions_and_excludes_generated_nodes(lab):
    root, provider = lab
    authored(root)
    agent = provider.resources["agents"]["agent_one"]["primary"]
    procedure = {"procedure_id": "proc", "version_id": "v1", "name": "Phone tree"}
    agent.update(name="Remote", procedures={"proc": procedure}, workflow={"nodes": {}, "edges": {}})
    with client(root) as api:
        _, imported = preview(api, "pull", kind="agents")
        assert "Phone tree" not in str(imported["files"])
        body, plan = preview(api, kind="agents")
        assert plan["items"][0]["procedures"] == {"proc": "v1"}
        procedure["version_id"] = "v2"
        apply(api, body, 422)
        assert not provider.writes
        procedure["version_id"] = None
        assert post(api, "deploy", kind="agents").status_code == 422
        procedure["version_id"] = "v2"
        apply(api, preview(api, kind="agents")[0])
        assert provider.writes[0][3]["procedures"] == {
            "proc": {"procedure_id": "proc", "version_id": "v2"}
        }
        apply(api, preview(api, "reconcile")[0])


@pytest.mark.parametrize(
    "settings",
    [
        {"archived": True},
        {"evaluation": {"criteria": [{"id": "service", "name": "Edited"}]}},
        {"data_collection": {"status": {"description": "Edited"}}},
        {"analysis_items": {"criteria": ["shared"]}},
    ],
)
def test_branch_review_cannot_publish_shared_analysis_or_archive_an_agent(lab, settings):
    root, provider = lab
    authored(root)
    policy(root, configuration(root, "beta"))
    data = deepcopy(AGENT)
    data["platform_settings"].update(settings)
    put(root, "other/reception.beta.yml", data)
    commit(root)
    with client(root) as api:
        assert post(api, "deploy", kind="agents").status_code == 422
        assert not provider.writes


def test_agent_edit_keeps_unchanged_inline_criteria_out_of_patch(lab):
    root, provider = lab
    authored(root)
    settings = {"evaluation": {"criteria": [{"id": "service"}]}, "archived": False}
    agent = provider.resources["agents"]["agent_one"]["primary"]
    agent["platform_settings"].update(settings)
    put(root, "agent_configs/reception.json", json.dumps({**agent, "name": "New"}))
    commit(root)
    with client(root) as api:
        apply(api, preview(api, kind="agents")[0])
        payload = provider.writes[0][3]
        assert payload["procedures"] == {}
        assert not (set(payload["platform_settings"]) & settings.keys())
        apply(api, preview(api, "reconcile")[0])


def test_shared_test_update_rechecks_and_preserves_folder(lab):
    root, provider = lab
    authored(root)
    provider.folders["test_one"] = "old"
    with client(root) as api:
        body, plan = preview(api, kind="tests")
        assert plan["items"][0]["parent_folder_id"] == "old"
        provider.folders["test_one"] = "new"
        apply(api, body, 422)
        assert not provider.writes
        apply(api, preview(api, kind="tests")[0])
        assert provider.writes[0][3]["parent_folder_id"] == "new"
        assert provider.folders["test_one"] == "new"
        apply(api, preview(api, "reconcile")[0])
        assert not preview(api, kind="tests")[1]["preview_revision"]


def test_pull_rejects_nested_null_in_toml_instead_of_dropping_it(lab):
    root, provider = lab
    authored(root)
    provider.resources["tests"]["test_one"]["dynamic_variables"] = {"example": {"key": None}}
    with client(root) as api:
        response = post(api, "pull", kind="tests")
        assert response.status_code == 422 and "JSON" in response.text
        assert not git(root, "status", "--porcelain")


def test_mixed_tool_pull_skips_unsupported_types_but_detects_registered_type_changes(lab):
    root, provider = lab
    authored(root)
    tools = provider.resources["tools"]
    tools["system"] = {"type": "system"}
    tools["mcp"] = {"type": "mcp"}
    with client(root) as api:
        body, plan = preview(api, "pull", kind="tools")
        assert [item["remote_id"] for item in plan["items"]] == ["tool_one"]
        assert sum("Skipped unsupported" in warning for warning in plan["warnings"]) == 2
        tools["tool_one"]["type"] = "system"
        apply(api, body, 422)
        assert post(api, "pull", kind="tools").status_code == 422
        assert not git(root, "status", "--porcelain")


def test_shared_folder_requires_explicit_parent_matching_any_path(lab):
    root, provider = lab
    authored(root)
    path = [{"id": "top"}, {"id": "nested"}]
    with client(root) as api:
        for summary in (
            {},
            {"folder_path": path},
            {"folder_path": path, "folder_parent_id": None},
            {"folder_path": path, "folder_parent_id": "top"},
            {"folder_parent_id": "not_visible"},
        ):
            provider.folder_summary = summary
            assert post(api, "deploy", kind="tests").status_code == 422
        assert not provider.writes
        provider.folder_summary = {"folder_path": path, "folder_parent_id": "nested"}
        body, plan = preview(api, kind="tests")
        assert plan["items"][0]["parent_folder_id"] == "nested"
        apply(api, body)
        assert provider.folders["test_one"] == "nested"
