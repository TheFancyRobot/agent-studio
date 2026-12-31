import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_studio import checkouts, starters
from agent_studio.api import create_app
from agent_studio.layouts import CONFIG, dump
from agent_studio.workspace import init
from agent_studio.worktree import Tree


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    return tmp_path / "repo"


def start(repo, provider):
    connections = starters.prepare(repo, provider, None, None)
    init(repo, split=True, plaintext=True, providers=connections)


def put(repo, path, content):
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content)
    return file


def client(repo):
    return TestClient(create_app(repo), base_url="http://127.0.0.1")


def catalog(api):
    return api.get("/api/resources").raise_for_status().json()


def draft(api, target, source):
    return {
        "edit_revision": catalog(api)["edit_revision"],
        "target": target,
        "source": source,
    }


def new(provider, kind, extension):
    return {
        "provider": provider,
        "environment": "dev",
        "kind": kind,
        "id": "desk",
        "extension": extension,
    }


def propose(api, body):
    result = api.post("/api/resources/preview", json=body).raise_for_status().json()
    return {**body, "preview_revision": result["preview_revision"]}, result


def test_new_vapi_prompt_and_direct_references_do_not_cross_orgs(repo):
    start(repo, "vapi")
    put(repo, "resources/dev/tools/look-up.yml", "type: function\n")
    put(repo, "resources/prod/tools/other.yml", "type: function\n")
    config = repo / CONFIG
    config.write_text(
        config.read_text().replace("        org: dev", "        org: dev\n      prod: {org: prod}")
    )
    with client(repo) as api:
        assert any(row["environment"] == "prod" for row in catalog(api)["resources"])
        target = new("vapi", "assistants", ".md")
        source = "---\nname: Desk\nmodel:\n  toolIds: [look-up, other]\n---\nWelcome.\n"
        body = draft(api, target, source)
        save, preview = propose(api, body)
        assert preview["missing"] == ["tools/other"]
        path = "resources/dev/assistants/desk.md"
        assert preview["path"] == path and "+Welcome." in preview["diff"]
        assert not (repo / path).exists()
        assert api.put("/api/resources", json=body).status_code == 422
        assert api.put("/api/resources", json={**save, "source": source + "!"}).status_code == 422
        assert not (repo / path).exists()
        result = api.put("/api/resources", json=save).raise_for_status().json()
        assert result["edit_revision"] == catalog(api)["edit_revision"]
        assert (repo / path).read_text() == source
        assert api.get("/api/resources/source", params={**result}).json()["source"] == source
        assert api.put("/api/resources", json=save).status_code == 422
        assert (
            api.post("/api/resources/preview", json=draft(api, target, source)).status_code == 422
        )


def test_edit_mapped_file_rejects_concurrent_changes_and_bad_source(repo):
    checkouts.initialize(repo)
    put(
        repo,
        CONFIG,
        dump(
            {
                "version": 1,
                "name": "Repair",
                "providers": {
                    "calls": {
                        "type": "vapi",
                        "root": "service",
                        "environments": {"sandbox": {"paths": {"assistants": "prompts/**/*.md"}}},
                    }
                },
            }
        ),
    )
    path = "service/prompts/english/intake.md"
    original = "---\r\nname: Desk\r\n---\r\nFirst\r\n"
    file = put(repo, path, original)
    with client(repo) as api:
        for invalid in ["---\nname: private-marker\nname: invalid\n---", "private-marker"]:
            response = api.post("/api/resources/preview", json=draft(api, path, invalid))
            assert response.status_code == 422 and "private-marker" not in response.text
        body = draft(api, path, "---\nname: Desk\n---\nSecond\n")
        save, _ = propose(api, body)
        file.write_text(original + "Outside edit")
        assert api.put("/api/resources", json=save).status_code == 422
        assert file.read_text().endswith("Outside edit")
        file.write_text(original)
        api.put("/api/resources", json=save).raise_for_status()
        assert file.read_bytes() == original.replace("First", "Second").encode()
        target = dict(new("calls", "assistants", ".md"), environment="sandbox")
        assert (
            api.post("/api/resources/preview", json=draft(api, target, original)).status_code == 422
        )


def test_elevenlabs_branch_ids_and_shared_registries(repo):
    start(repo, "elevenlabs")
    original = {
        "agents": [
            {
                "id": "agent_A",
                "branch_id": "main_id",
                "config": "agent_configs/reception.json",
                "branches": {"beta": {"config": "extra/beta.toml", "branch_id": "beta_B"}},
            }
        ]
    }
    registry = put(repo, "agents.json", json.dumps(original))
    put(repo, "agent_configs/reception.json", '{"name":"Desk"}')
    put(repo, "extra/beta.toml", 'name = "Beta"')
    with client(repo) as api:
        beta = next(r for r in catalog(api)["resources"] if r.get("branch"))
        assert beta["branch_id"] == "beta_B"
        save, _ = propose(api, draft(api, beta["path"], 'name = "Local beta"'))
        api.put("/api/resources", json=save).raise_for_status()
        assert registry.read_text() == json.dumps(original)
        for kind in ("agents", "tools", "tests"):
            data = {"name": "Desk"}
            if kind == "tools":
                data["type"] = "client"
            body = draft(api, new("elevenlabs", kind, ".json"), json.dumps(data))
            save, preview = propose(api, body)
            assert f"+++ {kind}.json" in preview["diff"]
            api.put("/api/resources", json=save).raise_for_status()
            updated = json.loads((repo / f"{kind}.json").read_text())
            entry = updated[kind][-1]
            assert entry["config"] == preview["path"] and "id" not in entry
            assert json.loads((repo / preview["path"]).read_text()) == data
            if kind == "tools":
                assert entry["type"] == "client"
        assert json.loads(registry.read_text())["agents"][:-1] == original["agents"]


def test_new_registry_entry_preserves_unrelated_text_and_precise_numbers(repo):
    start(repo, "elevenlabs")
    prefix = (
        '{"metadata": {"agents": [], "precision": 0.1234567890123456789012345},\r\n'
        ' "agents" : [ {"config":"agent_configs/old.json", "id":"a]1"}'
    )
    suffix = ' ], "extra": [1e-055, "untouched"]}\r\n'
    registry = repo / "agents.json"
    registry.write_bytes((prefix + suffix).encode())
    put(repo, "agent_configs/old.json", '{"name":"Old"}')
    with client(repo) as api:
        body = draft(api, new("elevenlabs", "agents", ".json"), '{"name":"Desk"}')
        save, _ = propose(api, body)
        api.put("/api/resources", json=save).raise_for_status()
    result = registry.read_bytes().decode()
    assert result.startswith(prefix + ",") and result.endswith(suffix)
    assert json.loads(result)["agents"][-1] == {"config": "agent_configs/desk.json"}


def test_unmapped_private_and_executable_files_are_not_writable(repo):
    start(repo, "vapi")
    for name in [".env.dev", "state/dev/state.json", "notes.yml"]:
        put(repo, name, "private-marker")
    code = put(repo, "resources/dev/tools/helper.ts", "throw Error('do not run')")
    with client(repo) as api:
        revision = catalog(api)["edit_revision"]
        for path in [
            ".env.dev",
            "state/dev/state.json",
            "notes.yml",
            "../notes.yml",
            "studio.config.yml",
        ]:
            bad = api.get("/api/resources/source", params={"path": path, "edit_revision": revision})
            assert bad.status_code == 422 and "private-marker" not in bad.text
        for target in [
            "resources/dev/tools/helper.ts",
            dict(new("vapi", "tools", ".yml"), id="../desk"),
            new("vapi", "tools", ".ts"),
            "notes.yml",
        ]:
            assert (
                api.post("/api/resources/preview", json=draft(api, target, "name: New")).status_code
                == 422
            )
        assert code.read_text().startswith("throw")
        assert (repo / "notes.yml").read_text() == "private-marker"


def test_rollback_and_registry_change_after_preview(repo, monkeypatch):
    start(repo, "elevenlabs")
    registry = repo / "agents.json"
    with client(repo) as api:
        target = new("elevenlabs", "agents", ".json")
        body = draft(api, target, '{"name": "Desk"}')
        save, preview = propose(api, body)
        registry.write_text('{"agents": [], "custom": true}')
        assert api.put("/api/resources", json=save).status_code == 422
        path = repo / preview["path"]
        assert not path.exists()
        assert api.post("/api/resources/preview", json=body).status_code == 422
        save, _ = propose(api, draft(api, target, body["source"]))
        original = Tree.replace

        def conflict(tree, file, old, new):
            if file == Path("agents.json"):
                raise ValueError("competing writer")
            original(tree, file, old, new)

        monkeypatch.setattr(Tree, "replace", conflict)
        assert api.put("/api/resources", json=save).status_code == 422
        assert not path.exists()
        assert registry.read_text() == '{"agents": [], "custom": true}'


def test_preview_is_bound_to_the_running_checkout(repo):
    other = repo.with_name("other")
    for root in (repo, other):
        start(root, "vapi")
    with client(repo) as a, client(other) as b:
        assert catalog(a)["mapping_revision"] == catalog(b)["mapping_revision"]
        target = new("vapi", "tools", ".yaml")
        body = draft(a, target, "type: function\n")
        save, preview = propose(a, body)
        assert b.post("/api/resources/preview", json=body).status_code == 422
        assert b.put("/api/resources", json=save).status_code == 422
        save_b = {**save, "edit_revision": catalog(b)["edit_revision"]}
        assert b.put("/api/resources", json=save_b).status_code == 422
        assert not (other / preview["path"]).exists()
    with client(repo) as restarted:
        assert restarted.put("/api/resources", json=save).status_code == 422
        assert not (repo / preview["path"]).exists()


@pytest.mark.parametrize(("kind", "type_name"), [("tests", "llm"), ("tools", "client")])
def test_registry_can_supply_an_omitted_config_type(repo, kind, type_name):
    start(repo, "elevenlabs")
    path = f"{kind[:-1]}_configs/a.json"
    file = put(repo, path, '{"name":"A"}')
    original = json.dumps({kind: [{"config": path, "type": type_name}]})
    registry = put(repo, f"{kind}.json", original)
    with client(repo) as api:
        save, preview = propose(api, draft(api, path, '{"name":"B"}'))
        assert registry.name not in preview["diff"]
        api.put("/api/resources", json=save).raise_for_status()
        for source in ('{"type":"webhook"}', '{"type":null}'):
            denied = api.post("/api/resources/preview", json=draft(api, path, source))
            assert denied.status_code == 422 and "registered type" in denied.text
    assert file.read_text() == '{"name":"B"}' and registry.read_text() == original


def test_type_change_cannot_desynchronize_registry(repo):
    start(repo, "elevenlabs")
    with client(repo) as api:
        save, preview = propose(
            api, draft(api, new("elevenlabs", "tools", ".json"), '{"type":"client"}')
        )
        api.put("/api/resources", json=save).raise_for_status()
        for source in ('{"type":"webhook"}', '{"name":"Dropped type"}'):
            change = draft(api, preview["path"], source)
            assert api.post("/api/resources/preview", json=change).status_code == 422
        assert json.loads((repo / preview["path"]).read_text())["type"] == "client"


def test_vapi_conflict_backups_and_annotated_references(repo):
    start(repo, "vapi")
    for path in ("desk.bkp.md", "desk.dashboard.yml", "phone.bkp.yaml"):
        put(repo, "resources/dev/assistants/" + path, "Private draft")
    path = "resources/dev/tools/hours.yml"
    put(repo, path, "type: function\n")
    with client(repo) as api:
        assert [r["path"] for r in catalog(api)["resources"]] == [path]
        target = dict(new("vapi", "assistants", ".yml"), id="welcome.bkp")
        assert (
            api.post("/api/resources/preview", json=draft(api, target, "name: Desk")).status_code
            == 422
        )
        _, preview = propose(api, draft(api, path, "type: function"))
        assert "Final newline removed" in preview["diff"]
        source = dump(
            {
                "name": "Desk",
                "hooks": [{"do": [{"toolId": "missing"}]}],
                "toolIds": ["other", "hours ## annotated"],
                "members": [{"assistantDestinations": [{"assistantId": "welcome"}]}],
                "personalityId": "a0000000-0000-4000-8000-000000000001",
            }
        )
        _, preview = propose(api, draft(api, new("vapi", "assistants", ".yml"), source))
        assert preview["missing"] == ["assistants/welcome", "tools/missing", "tools/other"]


@pytest.mark.parametrize(
    ("filename", "registration"),
    [("desk.yml", "desk.yml"), ("α\u0300\u0345.yml", "α\u0345\u0300.yml")],
)
def test_filtered_registry_paths_still_protect_ownership(repo, filename, registration):
    checkouts.initialize(repo)
    put(
        repo,
        CONFIG,
        dump(
            {
                "version": 1,
                "name": "Repair",
                "providers": {
                    "vapi": {"type": "vapi"},
                    "phone": {
                        "type": "elevenlabs",
                        "environments": {"dev": {"paths": {"agents": "agent_configs/"}}},
                    },
                },
            }
        ),
    )
    path = f"resources/dev/assistants/{filename}"
    file = put(repo, path, "name: Desk")
    registry = put(repo, "agents.json", '{"agents":[]}')
    with client(repo) as api:
        save, _ = propose(api, draft(api, path, "name: Available"))
        registry.write_text(
            json.dumps(
                {
                    "agents": [
                        {
                            "config": "outside/desk.json",
                            "id": "agent_A",
                            "branches": {
                                "production": {
                                    "config": f"resources/dev/assistants/{registration}",
                                    "branch_id": "production_A",
                                }
                            },
                        }
                    ]
                }
            )
        )
        response = api.put("/api/resources", json=save)
        assert response.status_code == 422 and "Overlapping" in response.text
        assert file.read_text() == "name: Desk"


def test_git_checkout_with_legacy_history_offers_its_own_mapped_files(repo):
    start(repo.with_name("unrelated"), "vapi")
    init(repo, plaintext=True)
    checkouts.git(repo, "init", "-q", "--template=")
    path = "resources/dev/tools/hours.yml"
    file = put(repo, path, "type: function\n")
    put(
        repo,
        CONFIG,
        dump(
            {
                "version": 1,
                "name": "Desk",
                "providers": {"vapi": {"type": "vapi"}},
                "studio": {"file": "studio.yaml"},
            }
        ),
    )
    with client(repo) as api:
        assert api.get("/api/project").json()["checkout"] == repo.name
        (other,) = checkouts.workspaces()
        assert api.get("/api/workspaces").json() == [
            {"name": repo.name, "id": "", "current": True, "port": None},
            {"name": "unrelated", "id": other["id"], "current": False, "port": None},
        ]
        save, _ = propose(api, draft(api, path, "type: function\n# desk\n"))
        api.put("/api/resources", json=save).raise_for_status()
        assert file.read_text().endswith("# desk\n")
    assert (repo / ".agent-studio").is_dir()
    assert len(checkouts.workspaces()) == 1
