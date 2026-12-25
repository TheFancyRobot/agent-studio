import asyncio
import json
import os
import time
from datetime import datetime
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_studio import cli, providers, storage
from agent_studio.api import create_app
from agent_studio.workspace import Workspace, init

VAPI = {
    "provider": "vapi",
    "name": "qa",
    "org_id": "private-org",
    "assistant_id": "private-id",
    "squad_id": "private-team",
    "key": "fake-key-with-no-real-access",
}
RETELL = {"provider": "retell", "name": "qa", "agent_id": "private-agent", "key": "fake-retell-key"}


@pytest.fixture(autouse=True)
def requests(monkeypatch):
    for name in tuple(os.environ):
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)
    calls = []

    async def handle(self, request):
        token = request.headers["authorization"]
        calls.append((request.method, request.url.path, token))
        if token == "Bearer rejected":
            return httpx.Response(401, json={"error": VAPI["key"]})
        if request.url.host == "api.retellai.com":
            assert request.url.path == "/get-chat-agent/private-agent" and request.method == "GET"
            return httpx.Response(200, json={"agent_id": "private-agent"})
        assert request.url.host == "api.vapi.ai"
        if request.method == "GET":
            return httpx.Response(
                200, json={"id": request.url.path.split("/")[-1], "orgId": "private-org"}
            )
        assert request.url.path == "/chat"
        return httpx.Response(
            200, json={"id": "chat", "output": [{"role": "assistant", "content": "Thursday at 10"}]}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return calls


def serve(root):
    return TestClient(create_app(root), base_url="http://127.0.0.1")


def test_encrypted_account_lifecycle(tmp_path, requests):
    init(tmp_path, examples=True)
    with serve(tmp_path) as client:
        result = client.post("/api/accounts", json=VAPI)
        assert result.status_code == 200, result.text
        saved = result.json()
        assert saved["targets"] == ["vapi.qa", "vapi-squad.qa"]
        assert client.post("/api/accounts", json=RETELL).is_success
        assert [c[:2] for c in requests] == [
            ("GET", "/assistant/private-id"),
            ("GET", "/squad/private-team"),
            ("GET", "/get-chat-agent/private-agent"),
        ]
        assert client.post("/api/accounts", json=VAPI).status_code == 422
        assert (
            client.post(
                "/api/accounts", json=dict(VAPI, revision=saved["revision"], key="rejected")
            ).status_code
            == 422
        )
        assert client.get("/api/project").json()["accounts"][0] == saved
        rotated = client.post(
            "/api/accounts", json=dict(VAPI, revision=saved["revision"], key="different-key")
        ).json()
        assert rotated["revision"] != saved["revision"]
    with serve(tmp_path) as client:
        project = client.get("/api/project").json()
        assert rotated in project["accounts"] and "retell.qa" in project["targets"]
        run = client.post("/api/runs", json={"selection": "confirm", "target": "vapi.qa"}).json()[
            "ids"
        ][0]
        for _ in range(100):
            row = client.get("/api/runs/" + run).json()
            if not row["busy"]:
                break
            time.sleep(0.01)
        assert row["verdict"] == "pass" and requests[-1] == (
            "POST",
            "/chat",
            "Bearer different-key",
        )
        for value in [
            VAPI["key"],
            RETELL["key"],
            "private-org",
            "private-id",
            "private-team",
            "different-key",
        ]:
            assert value not in json.dumps([project, row, saved, rotated])
            assert all(
                value.encode() not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()
            )
        ref = {"provider": "vapi", "name": "qa", "revision": saved["revision"]}
        assert client.post("/api/accounts/remove", json=ref).status_code == 422
        assert client.post(
            "/api/accounts/remove", json=dict(ref, revision=rotated["revision"])
        ).is_success
        assert client.get("/api/runs/" + run).json() == row
    with serve(tmp_path) as client:
        targets = client.get("/api/project").json()["targets"]
        assert (
            "vapi.qa" not in targets and "vapi-squad.qa" not in targets and "retell.qa" in targets
        )


@pytest.mark.parametrize(
    "ids", [{"org_id": "second-org", "assistant_id": "other"}, {"assistant_id": ""}]
)
def test_replacing_explicit_targets_keeps_the_saved_organization(
    tmp_path, monkeypatch, requests, ids
):
    init(tmp_path)
    with serve(tmp_path) as client:
        saved = client.post("/api/accounts", json=VAPI).json()
        ref = {k: saved[k] for k in ("provider", "name", "revision")}
        lookups = []

        async def second_account(self, request):
            assert (
                request.method == "GET" and request.headers["authorization"] == "Bearer second-key"
            )
            lookups.append(request.url.path)
            agent = {"orgId": "second-org", "id": "other", "name": "Reception"}
            replies = {"/assistant/other": agent, "/assistant": [agent], "/squad": []}
            return httpx.Response(200, json=replies[request.url.path])

        with monkeypatch.context() as patch:
            patch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", second_account)
            response = client.post("/api/accounts", json={**ref, **ids, "key": "second-key"})
        assert response.status_code == 422 and "organization" in response.text
        assert "second-key" not in response.text and "second-org" not in response.text
        assert lookups == ([] if ids["assistant_id"] else ["/assistant"])
    with serve(tmp_path) as client:
        assert client.get("/api/project").json()["accounts"] == [saved]
        retained = dict(VAPI, key="", revision=saved["revision"])
        requests.clear()
        assert client.post("/api/accounts", json=retained).is_success
        assert requests == [
            ("GET", "/assistant/private-id", "Bearer " + VAPI["key"]),
            ("GET", "/squad/private-team", "Bearer " + VAPI["key"]),
        ]


def test_first_catalog_discovery_preserves_launch_until_account_edit(tmp_path, monkeypatch):
    async def catalog(client, kind):
        yield {"id": VAPI[f"{kind}_id"], "orgId": VAPI["org_id"], "name": kind}

    monkeypatch.setattr(providers, "_vapi_catalog", catalog)
    init(tmp_path, examples=True)
    with serve(tmp_path) as client:
        assert client.post("/api/accounts", json=VAPI).is_success

    with serve(tmp_path) as client:
        project = client.get("/api/project").json()
        account = project["accounts"][0]
        assert not account["catalog_loaded"]
        ref = {k: account[k] for k in ("provider", "name", "revision")}
        revision = project["integration_revision"]
        launch = {"selection": "confirm", "integration_revision": revision}
        refreshed = client.post("/api/accounts/refresh", json=ref).json()
        assert refreshed["catalog_count"] == 2 and refreshed["revision"] != ref["revision"]
        assert client.post("/api/accounts/remove", json=ref).status_code == 422
        unchanged = client.get("/api/project").json()
        assert unchanged["accounts"][0]["revision"] == refreshed["revision"]
        assert unchanged["integration_revision"] == revision
        assert client.post("/api/runs", json=launch).is_success

        rotated = client.post(
            "/api/accounts", json=dict(VAPI, revision=refreshed["revision"], key="rotated-key")
        ).json()
        stale = client.post("/api/runs", json=launch)
        assert stale.status_code == 422 and "Integrations changed" in stale.text
        launch["integration_revision"] = client.get("/api/project").json()["integration_revision"]
        assert client.post(
            "/api/accounts/remove", json=dict(ref, revision=rotated["revision"])
        ).is_success
        stale = client.post("/api/runs", json=launch)
        assert stale.status_code == 422 and "Integrations changed" in stale.text


async def test_discovery_invalidates_an_apple_check_for_a_removed_target(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    monkeypatch.setenv("STUDIO_TTS_URL", "apple")
    monkeypatch.setenv("STUDIO_STT_URL", "apple")
    monkeypatch.setattr("agent_studio.apple.build", lambda: "fixture")
    account = providers.Account(provider="vapi", name="qa", org_id="org", key="fixture", voice=True)
    entry = providers.CatalogEntry(kind="assistant", id="test", name="Reception")
    monkeypatch.setattr(
        providers.Account, "discover", AsyncMock(side_effect=[(account, [entry]), (account, [])])
    )
    init(tmp_path)
    w = Workspace(tmp_path)
    try:
        saved = await w.save_account(account)
        await w.prepare_speech()
        revision = w.integration_revision()
        ref = providers.AccountRef(provider="vapi", name="qa", revision=saved["revision"])

        async def refresh_during_check(_check):
            assert w.apple_helper == "fixture"
            await w.refresh_account(ref)
            return None, "Stale Apple warning"

        with monkeypatch.context() as check:
            check.setattr(asyncio, "to_thread", refresh_during_check)
            await w.recheck_settings()
        assert not w.speech and w.integration_revision() == revision
        assert w.speech_issue is None and w.apple_helper is None
    finally:
        await w.stop()


def test_plaintext_rejects_valid_account(tmp_path, requests):
    init(tmp_path, plaintext=True)
    with serve(tmp_path) as client:
        result = client.post("/api/accounts", json=VAPI)
        assert result.status_code == 422 and "Encrypt this workspace" in result.text
        assert VAPI["key"] not in result.text and not requests


def test_encrypted_rejects_invalid_secrets_before_lookup(tmp_path, requests):
    init(tmp_path)
    with serve(tmp_path) as client:
        for body in [
            dict(VAPI, key=""),
            dict(VAPI, key="x" * 4097),
            dict(VAPI, key="bad " + VAPI["key"]),
            dict(VAPI, name="../qa"),
            dict(VAPI, url="https://example.org"),
            dict(VAPI, squad_id="../secret"),
        ]:
            result = client.post("/api/accounts", json=body)
            assert result.status_code == 422 and VAPI["key"] not in result.text
            assert not requests
        assert (
            client.post(
                "/api/accounts",
                content=b'{"key":"' + VAPI["key"].encode(),
                headers={"Content-Type": "application/json"},
            ).status_code
            == 422
        )
        assert client.post("/api/accounts", json=dict(VAPI, key="x" * 9000)).status_code == 413
        assert not requests


def test_environment_replaces_whole_account(tmp_path, monkeypatch):
    init(tmp_path)
    with serve(tmp_path) as client:
        assert client.post("/api/accounts", json=VAPI).is_success
    with monkeypatch.context() as env:
        env.setenv("STUDIO_VAPI_PROFILES", "qa")
        env.setenv("STUDIO_VAPI_QA_ASSISTANT_ID", "environment-id")
        env.setenv("STUDIO_VAPI_QA_KEY", "environment-key")
        env.setenv("STUDIO_VAPI_QA_ORG_ID", "environment-org")
        with serve(tmp_path) as client:
            p = client.get("/api/project").json()
            assert "vapi-squad.qa" not in p["targets"] and p["accounts"][0]["overridden"]
    with serve(tmp_path) as client:
        assert "vapi-squad.qa" in client.get("/api/project").json()["targets"]


async def test_client_import_keeps_keys_out_of_tools(tmp_path, monkeypatch):
    from mcp import Client

    init(tmp_path)
    for field in ["key", "org_id", "assistant_id", "squad_id"]:
        monkeypatch.setenv("STUDIO_VAPI_QA_" + field.upper(), VAPI[field])
    with serve(tmp_path) as client:

        def request(method, url, **kwargs):
            return client.request(method, httpx.URL(url).path, json=kwargs["json"])

        monkeypatch.setattr(httpx, "request", request)
        async with Client(cli.mcp_server()) as session:
            tools = (await session.list_tools()).tools
            remove = next(t for t in tools if t.name == "remove_account")
            assert remove.description == cli.remove_account.__doc__
            result = await session.call_tool("save_account", {"provider": "vapi", "name": "qa"})
            assert not result.is_error and VAPI["key"] not in str(result)
            revision = json.loads(result.content[0].text)["revision"]
            assert cli.remove_account("vapi", "qa", revision) == {"removed": True}


def test_voice_opt_in_survives_restart_without_speech(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    init(tmp_path)
    with monkeypatch.context() as env:
        env.setenv("STUDIO_TTS_URL", "apple")
        env.setenv("STUDIO_STT_URL", "http://localhost:5050")
        env.setenv("STUDIO_STT_MODEL", "fixture")
        with serve(tmp_path) as client:
            result = client.post("/api/accounts", json=dict(VAPI, voice=True))
            assert result.is_success, result.text
            assert "vapi-squad-voice.qa" in result.json()["targets"]
        with serve(tmp_path) as client:
            assert "vapi-voice.qa" in client.get("/api/project").json()["targets"]
    with serve(tmp_path) as client:
        p = client.get("/api/project").json()
        assert p["accounts"][0]["voice"]
        assert "vapi.qa" in p["targets"] and "vapi-voice.qa" not in p["targets"]


def test_save_voice_before_speech_keeps_discovered_chat(tmp_path, monkeypatch):
    calls = []

    async def catalog(self, request):
        calls.append(request.url.path)
        entry = {"id": VAPI["assistant_id"], "orgId": VAPI["org_id"], "name": "Reception"}
        return httpx.Response(200, json=[entry] if request.url.path == "/assistant" else [])

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", catalog)
    monkeypatch.setattr("agent_studio.adapters.version", lambda name: "fixture")
    monkeypatch.setattr("agent_studio.transcription.find_spec", lambda name: object())
    listener = AsyncMock(return_value=True)
    monkeypatch.setattr("agent_studio.transcription._listening", listener)
    monkeypatch.setattr("agent_studio.transcription._recognizer", AsyncMock(return_value=True))
    init(tmp_path)
    with serve(tmp_path) as client:
        body = {"provider": "vapi", "name": "qa", "key": VAPI["key"], "voice": True}
        result = client.post("/api/accounts", json=body)
        assert result.is_success, result.text
        saved = result.json()
        assert saved["voice"] and saved["catalog_count"] == 1
        (target,) = saved["targets"]
        project = client.get("/api/project").json()
        issues = " ".join(project["settings_issues"])
        assert "vapi.qa" in issues and "Caller voice" in issues and "Reply transcription" in issues
        assert VAPI["key"] not in json.dumps(project)

    with serve(tmp_path) as client:
        project = client.get("/api/project").json()
        assert project["accounts"] == [saved]
        assert project["targets"][target]["label"] == "Reception"
        assert project["targets"][target]["mode"] == "text"
        assert " ".join(project["settings_issues"]) == issues
        speech = {"provider": "wyoming://127.0.0.1:10300"}
        tts = client.post("/api/integrations", json={**speech, "role": "tts"})
        assert tts.is_success
        issues = " ".join(client.get("/api/project").json()["settings_issues"])
        assert "Reply transcription" in issues and "Caller voice" not in issues
        assert client.post("/api/integrations", json={**speech, "role": "stt"}).is_success
        project = client.get("/api/project").json()
        listener.assert_awaited_once_with("127.0.0.1", 10300)
        assert not project["settings_issues"]
        assert target.replace("vapi.", "vapi-voice.") in project["targets"]
        role = {"role": "tts", "revision": tts.json()["revision"]}
        assert client.post("/api/integrations/remove", json=role).is_success
        issues = " ".join(client.get("/api/project").json()["settings_issues"])
        assert "Caller voice" in issues and "Reply transcription" not in issues
        assert calls == ["/assistant", "/squad"]
        ref = {"provider": "vapi", "name": "qa", "revision": saved["revision"]}
        assert client.post("/api/accounts", json={**ref, "voice": False}).is_success
        assert not client.get("/api/project").json()["settings_issues"]


def test_save_voice_without_voice_extra(tmp_path, monkeypatch, requests):
    from importlib.metadata import PackageNotFoundError

    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr("agent_studio.adapters.version", missing)
    monkeypatch.setenv("STUDIO_TTS_URL", "apple")
    monkeypatch.setenv("STUDIO_STT_URL", "http://localhost:5050")
    monkeypatch.setenv("STUDIO_STT_MODEL", "fixture")
    init(tmp_path, examples=True)
    with serve(tmp_path) as client:
        result = client.post("/api/accounts", json=dict(VAPI, voice=True))
        assert result.is_success, result.text
        project = client.get("/api/project").json()
        issues = " ".join(project["settings_issues"])
        assert "vapi.qa" in issues and "voice extra" in issues
        assert "vapi.qa" in project["targets"] and "vapi-voice.qa" not in project["targets"]
        blocked = client.post("/api/runs", json={"selection": "confirm", "target": "vapi-voice.qa"})
        assert blocked.status_code == 422 and len(requests) == 2


def test_remove_validation_cannot_echo_credentials(tmp_path):
    init(tmp_path)
    with serve(tmp_path) as client:
        result = client.post("/api/accounts/remove", json=VAPI)
        assert result.status_code == 422 and VAPI["key"] not in result.text


def test_discovered_vapi_targets_persist_and_switch(tmp_path, monkeypatch):
    org = "fixture-org"
    key = "fake-catalog-key"
    lists = {
        "/assistant": [{"id": "fixture-assistant", "orgId": org, "name": "Reception"}],
        "/squad": [{"id": "fixture-squad", "orgId": org, "name": "Support"}],
    }
    launches = []
    requests = []

    async def handle(self, request):
        assert request.url.host == "api.vapi.ai"
        assert request.headers["Authorization"] == f"Bearer {key}"
        path = request.url.path
        requests.append((request.method, path))
        if path in lists:
            assert request.method == "GET"
            return httpx.Response(200, json=lists[path])
        if request.method == "GET":
            id = path.split("/")[-1]
            return httpx.Response(200, json={"id": id, "orgId": org})
        assert path == "/chat"
        launches.append(json.loads(request.content))
        return httpx.Response(
            200, json={"id": "chat", "output": [{"role": "assistant", "content": "Thursday at 10"}]}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    init(tmp_path, examples=True)
    body = {"provider": "vapi", "name": "qa", "key": key}

    def launch(client, **overrides):
        answer = client.post("/api/runs", json={"selection": "confirm", **overrides})
        assert answer.is_success, answer.text
        run = answer.json()["ids"][0]
        for _ in range(100):
            row = client.get("/api/runs/" + run).json()
            if not row["busy"]:
                break
            time.sleep(0.01)
        assert row["verdict"] == "pass"
        return row

    with serve(tmp_path) as client:
        response = client.post("/api/accounts", json=body)
        assert response.is_success, response.text
        saved = response.json()
        assert saved["catalog_loaded"] and saved["catalog_count"] == 2
        assert requests == [("GET", "/assistant"), ("GET", "/squad")]

    with serve(tmp_path) as client:
        project = client.get("/api/project").json()
        assert requests == [("GET", "/assistant"), ("GET", "/squad")]
        targets = {
            meta["kind"]: name
            for name, meta in project["targets"].items()
            if meta.get("account") == "vapi.qa"
        }
        assert project["targets"][targets["assistant"]]["label"] == "Reception"
        assert project["targets"][targets["squad"]]["label"] == "Support"
        for value in (key, org, "fixture-assistant", "fixture-squad"):
            assert value not in json.dumps(project)
        definition = project["definition"]
        next(s for s in definition["scenarios"] if s["id"] == "confirm")["target"] = targets[
            "assistant"
        ]
        assert client.put(
            "/api/project", json={"definition": definition, "revision": project["revision"]}
        ).is_success
        original = launch(client, key="saved-selector")
        assert original["target_account"] == "vapi.qa"
        assert (
            original["target"] == targets["assistant"] and original["target_label"] == "Reception"
        )
        launched_squad = launch(client, target=targets["squad"])
        assert launched_squad["target_label"] == "Support"
        assert launches[0]["assistantId"] == "fixture-assistant" and "squadId" not in launches[0]
        assert launches[1]["squadId"] == "fixture-squad" and "assistantId" not in launches[1]

        ref = {"provider": "vapi", "name": "qa", "revision": saved["revision"]}
        explicit = client.post(
            "/api/accounts", json={**ref, "org_id": org, "assistant_id": "fixture-assistant"}
        )
        assert explicit.is_success, explicit.text
        saved = explicit.json()
        ref["revision"] = saved["revision"]
        current_targets = client.get("/api/project").json()["targets"]
        assert current_targets["vapi.qa"]["alias"] is True
        assert "alias" not in current_targets[targets["assistant"]]
        assert launch(client)["target"] == targets["assistant"]
        assert launch(client, target="vapi.qa")["target_label"] == "Reception"

        lists["/squad"][0]["orgId"] = "different-org"
        response = client.post("/api/accounts/refresh", json=ref)
        assert response.status_code == 422 and "organization" in response.text
        assert client.get("/api/project").json()["accounts"] == [saved]
        lists["/assistant"][0]["name"] = "Reception renamed"
        lists["/squad"] = []
        revision = client.get("/api/project").json()["integration_revision"]
        refreshed = client.post("/api/accounts/refresh", json=ref).json()
        current = client.get("/api/project").json()
        assert refreshed["catalog_count"] == 1 and refreshed["revision"] != saved["revision"]
        assert current["targets"][targets["assistant"]]["label"] == "Reception renamed"
        assert targets["squad"] not in current["targets"]
        missing = client.post(
            "/api/runs",
            json={
                "selection": "confirm",
                "target": targets["squad"],
                "integration_revision": revision,
            },
        )
        assert missing.status_code == 422 and "not configured" in missing.text
        assert client.get("/api/runs/" + launched_squad["id"]).json()["target_label"] == "Support"
        row = next(row for row in client.get("/api/runs").json() if row["id"] == original["id"])
        assert row["target_label"] == "Reception"
        assert row["target_account"] == "vapi.qa" and row["mode"] == original["mode"]
        count = len(requests)
        assert client.post("/api/accounts/refresh", json=ref).status_code == 422
        assert launch(client, key="saved-selector")["id"] == original["id"]
        assert len(requests) == count

    with serve(tmp_path) as client:
        current = client.get("/api/project").json()["targets"]
        assert current["vapi.qa"]["alias"] is True
        assert current[targets["assistant"]]["label"] == "Reception renamed"
        assert launch(client)["target"] == targets["assistant"]
        assert launch(client, target="vapi.qa")["target_label"] == "Reception renamed"


def test_vapi_catalog_filters_full_timestamp_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "CATALOG_PAGE_SIZE", 2)
    # Reverse neither timestamp nor ID order to avoid assuming a server sort order.
    records = [
        {"id": id, "name": id, "orgId": "test-org", "createdAt": f"2026-01-0{day}T00:00:00Z"}
        for id, day in [("a", 2), ("b", 1), ("c", 2), ("d", 3), ("e", 2)]
    ]
    requests = []

    async def handle(self, request):
        assert request.method == "GET"
        if request.url.path == "/squad":
            return httpx.Response(200, json=[])
        assert request.url.path == "/assistant"
        query = request.url.params
        requests.append(dict(query))
        candidates = records
        for suffix, match in (
            ("Gt", lambda a, b: a > b),
            ("Ge", lambda a, b: a >= b),
            ("Lt", lambda a, b: a < b),
            ("Le", lambda a, b: a <= b),
        ):
            if boundary := query.get("createdAt" + suffix):
                candidates = [
                    r
                    for r in candidates
                    if match(
                        datetime.fromisoformat(r["createdAt"]), datetime.fromisoformat(boundary)
                    )
                ]
        return httpx.Response(200, json=candidates[: int(query["limit"])])

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    init(tmp_path)
    with serve(tmp_path) as client:
        response = client.post(
            "/api/accounts", json={"provider": "vapi", "name": "demo", "key": "fixture-key"}
        )
        assert response.is_success, response.text
        assert response.json()["catalog_count"] == 5
        assert any("createdAtLe" in params for params in requests)


def test_retell_voice_only_account_saves_without_chat_targets(tmp_path, monkeypatch):
    async def handle(self, request):
        assert request.url.path == "/v2/list-agents"
        channel = json.loads(request.content)["filter_criteria"]["channel"]
        if channel.get("type") != "string":
            return httpx.Response(400, json={"error_message": "channel requires type"})
        assert channel == {"type": "string", "op": "eq", "value": "chat"}
        return httpx.Response(200, json={"items": [], "has_more": False})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    init(tmp_path)
    with serve(tmp_path) as client:
        body = {"provider": "retell", "name": "test", "key": "fake-retell-key"}
        response = client.post("/api/accounts", json=body)
        assert response.is_success, response.text
        saved = response.json()
        assert saved["catalog_loaded"] and saved["catalog_count"] == 0 and not saved["targets"]
    with serve(tmp_path) as client:
        project = client.get("/api/project")
        assert project.json()["accounts"] == [saved]
        assert "retell.test has no active chat agents" in " ".join(
            project.json()["settings_issues"]
        )
        assert body["key"] not in project.text


def test_retell_catalog_pages_and_migrates(tmp_path, monkeypatch):
    calls = []

    async def handle(self, request):
        assert request.url.host == "api.retellai.com" and request.url.path == "/v2/list-agents"
        assert request.method == "POST" and json.loads(request.content) == {
            "filter_criteria": {"channel": {"type": "string", "op": "eq", "value": "chat"}}
        }
        cursor = request.url.params.get("pagination_key")
        calls.append(cursor)

        def entry(id, channel="chat", suspended=False):
            return {"agent_id": id, "agent_name": id, "channel": channel, "is_suspended": suspended}

        if cursor is None:
            return httpx.Response(
                200,
                json={
                    "has_more": True,
                    "pagination_key": "second-page",
                    "items": [
                        entry("Reception"),
                        entry("Voice", "voice"),
                        entry("Disabled", suspended=True),
                    ],
                },
            )
        assert cursor == "second-page"
        return httpx.Response(200, json={"has_more": False, "items": [entry("Support")]})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    root = tmp_path / "lab"
    init(root, plaintext=True)
    headers = {"X-Studio-Storage": "plaintext"}
    with serve(root) as client:
        assert client.post("/api/settings/plaintext", json={"enabled": True}).is_success
        body = {"provider": "retell", "name": "qa", "key": "fixture-retell-key"}
        response = client.post("/api/accounts", headers=headers, json=body)
        assert response.is_success, response.text
        account = response.json()
        assert account["catalog_count"] == 2
        ref = {"provider": "retell", "name": "qa", "revision": account["revision"]}
        assert client.post("/api/accounts/refresh", json=ref).status_code == 422
        assert calls == [None, "second-page"]
        assert client.post("/api/accounts/refresh", headers=headers, json=ref).is_success
        assert calls == [None, "second-page"] * 2
    storage.encrypt(root, tmp_path / "backup")
    with serve(root) as client:
        targets = client.get("/api/project").json()["targets"]
        assert {t["label"] for t in targets.values() if t.get("account") == "retell.qa"} == {
            "Reception",
            "Support",
        }


def test_replace_and_refresh_preserve_discovered_voice_selectors(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    monkeypatch.setenv("STUDIO_TTS_URL", "http://127.0.0.1:5050")
    monkeypatch.setenv("STUDIO_TTS_MODEL", "fixture")
    monkeypatch.setenv("STUDIO_TTS_VOICE", "sample")
    monkeypatch.setenv("STUDIO_STT_URL", "http://127.0.0.1:5050")
    monkeypatch.setenv("STUDIO_STT_MODEL", "fixture")
    existing = httpx.AsyncHTTPTransport.handle_async_request

    async def handle(self, request):
        if request.url.path in ("/assistant", "/squad"):
            resource = request.url.path[1:]
            assert request.headers["Authorization"] == f"Bearer {VAPI['key']}"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": VAPI[resource + "_id"],
                        "orgId": VAPI["org_id"],
                        "name": f"Legacy {resource}",
                    },
                    {
                        "id": "next-" + resource,
                        "orgId": VAPI["org_id"],
                        "name": f"Another {resource}",
                    },
                ],
            )
        return await existing(self, request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    init(tmp_path, examples=True)

    # Validate voice launch dispatch without opening a call or audio worker.
    async def complete(self, run, scenario):
        run.update(busy=False, execution="completed")
        self.store(run)

    monkeypatch.setattr(Workspace, "execute", complete)
    with serve(tmp_path) as client:
        body = {k: VAPI[k] for k in ("provider", "name", "key")}
        saved = client.post("/api/accounts", json={**body, "voice": True}).json()
        assert saved["catalog_loaded"] and len(saved["targets"]) == 8
        targets = client.get("/api/project").json()["targets"]
        canonical = next(
            name
            for name, target in targets.items()
            if target.get("label") == "Legacy assistant" and target["mode"] == "audio"
        )
        ref = {"provider": "vapi", "name": "qa", "revision": saved["revision"]}
        edited = client.post("/api/accounts", json={**VAPI, **ref, "key": "", "voice": True})
        assert edited.is_success, edited.text
        account = edited.json()
        assert account["catalog_count"] == 4 and len(account["targets"]) == 12
        targets = client.get("/api/project").json()["targets"]
        assert targets["vapi-squad-voice.qa"]["alias"] is True
        assert (
            targets[canonical]["label"] == "Legacy assistant" and "alias" not in targets[canonical]
        )
        assert client.post(
            "/api/accounts/refresh", json={**ref, "revision": account["revision"]}
        ).is_success

    with serve(tmp_path) as client:
        targets = client.get("/api/project").json()["targets"]
        assert targets["vapi-voice.qa"]["alias"] is True and "alias" not in targets[canonical]
        for name in (canonical, "vapi-voice.qa"):
            assert set(targets[name]["speech"]) == {"stt", "tts"}
            reply = client.post("/api/runs", json={"target": name, "selection": "confirm"})
            assert reply.is_success, reply.text
            run = client.get("/api/runs/" + reply.json()["ids"][0]).json()
            assert (
                run["target"] == name
                and run["mode"] == "audio"
                and run["target_label"] == "Legacy assistant"
            )


def test_retell_voice_is_opt_in_and_distinct_from_chat(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    pytest.importorskip("aiortc")
    calls = []

    async def catalog(self, request):
        assert request.url.host == "api.retellai.com"
        assert request.url.path == "/v2/list-agents"
        assert request.headers["authorization"] == "Bearer fake-retell-key"
        channel = json.loads(request.content)["filter_criteria"]["channel"]
        assert channel == {"type": "string", "op": "eq", "value": channel["value"]}
        calls.append(channel["value"])
        rows = [
            {"agent_id": "desk", "agent_name": "Front desk", "channel": "chat"},
            {"agent_id": "talk", "agent_name": "Front desk", "channel": "voice"},
            {"agent_id": "disabled", "channel": "voice", "is_suspended": True},
        ]
        return httpx.Response(200, json={"has_more": False, "items": rows})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", catalog)
    monkeypatch.setenv("STUDIO_TTS_URL", "apple")
    monkeypatch.setenv("STUDIO_STT_URL", "http://localhost:5050")
    monkeypatch.setenv("STUDIO_STT_MODEL", "fixture")
    init(tmp_path)
    ref = {"provider": "retell", "name": "qa"}
    with serve(tmp_path) as client:
        saved = client.post("/api/accounts", json=dict(ref, key=RETELL["key"])).json()
        (chat,) = saved["targets"]
        assert chat.startswith("retell.qa.") and calls == ["chat"]
        result = client.post(
            "/api/accounts", json=dict(ref, key="", revision=saved["revision"], voice=True)
        )
        assert result.is_success, result.text
        enabled = result.json()
        assert enabled["catalog_count"] == 2 and calls == ["chat", "chat", "voice"]
        (voice,) = set(enabled["targets"]) - {chat}
        assert voice.startswith("retell-voice.qa.")
    with serve(tmp_path) as client:
        p = client.get("/api/project").json()
        assert p["targets"][voice]["mode"] == "audio" and p["targets"][chat]["mode"] == "text"
        assert p["targets"][voice]["label"] == "Front desk"
        assert (
            p["targets"][voice]["kind"] == "agent" and p["targets"][voice]["account"] == "retell.qa"
        )
        assert p["targets"][voice]["speech"]["tts"] and not p["settings_issues"]
        assert RETELL["key"] not in json.dumps(p)
        refreshed = client.post(
            "/api/accounts/refresh", json=dict(ref, revision=enabled["revision"])
        ).json()
        assert set(refreshed["targets"]) == {chat, voice}
        disabled = client.post(
            "/api/accounts", json=dict(ref, revision=refreshed["revision"], voice=False)
        ).json()
        assert disabled["targets"] == [chat] and disabled["catalog_count"] == 1
        assert voice not in client.get("/api/project").json()["targets"]
        assert not client.get("/api/runs").json()
    assert calls == ["chat", "chat", "voice", "chat", "voice", "chat"]


def test_retell_voice_only_discovery_before_speech_setup(tmp_path, monkeypatch):
    async def catalog(self, request):
        assert request.url.path == "/v2/list-agents"
        rows = [{"agent_id": "talk", "agent_name": "Demo", "channel": "voice"}]
        return httpx.Response(200, json={"has_more": False, "items": rows})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", catalog)
    init(tmp_path)
    with serve(tmp_path) as client:
        result = client.post(
            "/api/accounts",
            json={"provider": "retell", "name": "qa", "key": RETELL["key"], "voice": True},
        )
        assert result.is_success, result.text
        assert result.json()["catalog_count"] == 1 and not result.json()["targets"]
        issues = " ".join(client.get("/api/project").json()["settings_issues"])
        assert "Caller voice" in issues and "Reply transcription" in issues
        assert "no targets" not in issues and "no active" not in issues
