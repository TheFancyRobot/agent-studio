import os
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_studio import cli
from agent_studio.api import create_app
from agent_studio.workspace import init

KEY = "fictional-test-credential-123"
SAVE = "/api/inference-keys"
REMOVE = SAVE + "/remove"


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    for name in os.environ.copy():
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)
    for role in ("JUDGE", "TARGET", "CALLER"):
        monkeypatch.setenv(f"STUDIO_{role}_KEY_SOURCE", "workspace")
        monkeypatch.setenv(f"STUDIO_{role}_URL", "azure:fictional")
        monkeypatch.setenv(f"STUDIO_{role}_MODEL", "sample")
    sent = []

    async def handle(self, request):
        assert str(request.url) == "https://fictional.openai.azure.com/openai/v1/chat/completions"
        sent.append(request.headers["api-key"])
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Thursday at 10 AM"}}]}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return sent


def server(root):
    return TestClient(create_app(root), base_url="http://127.0.0.1")


def test_key_lifecycle_and_target_isolation(tmp_path, keys):
    init(tmp_path, examples=True)
    data = {"role": "target", "provider": "azure:fictional", "key": KEY}
    with server(tmp_path) as c:
        project = c.get("/api/project").json()
        assert "chat" not in project["targets"]
        assert "Chat target" in " ".join(project["settings_issues"])
        saved = c.post(SAVE, json=data)
        assert saved.is_success and KEY not in saved.text
        assert "Chat target" not in " ".join(c.get("/api/project").json()["settings_issues"])
        revision = saved.json()["revision"]
        assert c.post(SAVE, json=data).status_code == 422
        rotated = c.post(SAVE, json=data | {"revision": revision, "key": KEY + "-2"}).json()
        assert rotated["active"] and rotated["revision"] != revision
        assert not keys
    with server(tmp_path) as c:
        project = c.get("/api/project")
        assert "chat" in project.json()["targets"]
        assert KEY not in project.text
        assert project.json()["judge"] is None and project.json()["caller"] is None
        id = c.post("/api/runs", json={"selection": "confirm", "target": "chat"}).json()["ids"][0]
        for _ in range(100):
            run = c.get("/api/runs/" + id)
            if not run.json()["busy"]:
                break
            time.sleep(0.02)
        assert run.json()["verdict"] == "pass" and KEY not in run.text
        assert keys == [KEY + "-2"]
        ref = {"role": "target", "provider": "azure:fictional", "revision": revision}
        assert c.post(REMOVE, json=ref).status_code == 422
        assert c.post(REMOVE, json=ref | {"revision": rotated["revision"]}).is_success
    with server(tmp_path) as c:
        assert "chat" not in c.get("/api/project").json()["targets"]
    for file in tmp_path.rglob("*"):
        if file.is_file():
            assert KEY.encode() not in file.read_bytes()


@pytest.mark.parametrize("role", ["caller", "judge"])
def test_provider_changes_and_environment_override(tmp_path, role, monkeypatch):
    init(tmp_path)
    data = {"role": role, "provider": "azure:fictional", "key": KEY}
    with server(tmp_path) as c:
        saved = c.post(SAVE, json=data).json()
        assert c.get("/api/project").json()[role]["host"] == "fictional.openai.azure.com"
    prefix = f"STUDIO_{role.upper()}_"
    monkeypatch.setenv(prefix + "URL", "azure:other")
    with server(tmp_path) as c:
        project = c.get("/api/project").json()
        assert not project[role] and not project["inference_keys"][role]["active"]
        assert "inactive key" in " ".join(project["settings_issues"])
        assert (
            c.post(
                SAVE, json=data | {"provider": "azure:other", "revision": saved["revision"]}
            ).status_code
            == 422
        )
    monkeypatch.delenv(prefix + "KEY_SOURCE")
    monkeypatch.setenv(prefix + "KEY", "environment-key")
    with server(tmp_path) as c:
        ref = {"role": role, "revision": saved["revision"], "provider": "azure:fictional"}
        assert c.post(REMOVE, json=ref).is_success
        project = c.get("/api/project").json()
        assert project[role]["host"] == "other.openai.azure.com"
        assert role not in project["inference_keys"]


def test_no_plaintext_or_invalid_secrets(tmp_path):
    init(tmp_path, plaintext=True)
    with server(tmp_path) as c:
        assert "Security" in " ".join(c.get("/api/project").json()["settings_issues"])
        data = {"role": "judge", "provider": "azure:fictional", "key": KEY}
        for body in [data, data | {"extra": KEY}, data | {"key": None}, data | {"key": KEY * 500}]:
            response = c.post(SAVE, json=body)
            assert response.status_code in {422, 413} and KEY not in response.text
    assert all(KEY.encode() not in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())


def test_wrong_destination_and_busy_workspace(tmp_path):
    init(tmp_path, examples=True)
    with server(tmp_path) as c:
        data = {"role": "judge", "provider": "azure:fictional", "key": KEY}
        for body in [data | {"provider": "azure:other"}, data | {"key": KEY + "\n"}]:
            response = c.post(SAVE, json=body)
            assert response.status_code == 422 and KEY not in response.text
        id = c.post("/api/runs", json={"selection": "confirm", "manual": True}).json()["ids"][0]
        assert "finish" in c.post(SAVE, json=data).text
        c.post("/api/runs/" + id + "/cancel", json={})


@pytest.mark.parametrize(
    "field,value",
    [
        ("KEY_SOURCE", "unknown"),
        ("URL", "plugin:test"),
        ("URL", "https://example.org/v1"),
        ("KEY", KEY),
    ],
)
def test_operator_settings_fail_closed(tmp_path, monkeypatch, field, value):
    init(tmp_path)
    monkeypatch.setenv("STUDIO_TARGET_" + field, value)
    with pytest.raises(ValueError) as exc:
        create_app(tmp_path)
    assert KEY not in str(exc.value)


def test_client_uses_only_fixed_role_variables(monkeypatch):
    monkeypatch.setenv("STUDIO_JUDGE_KEY", KEY)
    monkeypatch.setattr(cli, "call", lambda method, path, **fields: fields)
    assert cli.save_inference_key("judge") == {
        "provider": "azure:fictional",
        "role": "judge",
        "key": KEY,
        "revision": "",
    }
    with pytest.raises(cli.StudioInputError):
        cli.save_inference_key("vapi")
