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
        "mapping_revision": catalog(api)["mapping_revision"],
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
        assert result["mapping_revision"] == catalog(api)["mapping_revision"]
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


def test_unmapped_private_and_executable_files_are_not_writable(repo):
    start(repo, "vapi")
    for name in [".env.dev", "state/dev/state.json", "notes.yml"]:
        put(repo, name, "private-marker")
    code = put(repo, "resources/dev/tools/helper.ts", "throw Error('do not run')")
    with client(repo) as api:
        revision = catalog(api)["mapping_revision"]
        for path in [
            ".env.dev",
            "state/dev/state.json",
            "notes.yml",
            "../notes.yml",
            "studio.config.yml",
        ]:
            bad = api.get(
                "/api/resources/source", params={"path": path, "mapping_revision": revision}
            )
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
        save, _ = propose(api, body)
        original = Tree.replace

        def conflict(tree, file, old, new):
            if file == Path("agents.json"):
                raise ValueError("competing writer")
            original(tree, file, old, new)

        monkeypatch.setattr(Tree, "replace", conflict)
        assert api.put("/api/resources", json=save).status_code == 422
        assert not path.exists()
        assert registry.read_text() == '{"agents": [], "custom": true}'
