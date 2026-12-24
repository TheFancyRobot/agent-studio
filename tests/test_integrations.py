import json
import os
import time

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from agent_studio import storage
from agent_studio.api import create_app
from agent_studio.providers import synthesize, transcribe
from agent_studio.workspace import Workspace, init

SAVE = "/api/integrations"
REMOVE = SAVE + "/remove"
CONSENT = "/api/settings/plaintext"
PLAIN = {"X-Studio-Storage": "plaintext"}
KEY = "disposable-credential"
TARGET = {"role": "target", "provider": "openai", "model": "sample", "key": KEY}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in tuple(os.environ):
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)


def server(root):
    return TestClient(create_app(root), base_url="http://127.0.0.1")


def test_settings_live_and_reopened(tmp_path, monkeypatch):
    sent = []

    async def reply(self, request):
        sent.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Thursday at 10 AM"}}]}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reply)
    init(tmp_path, examples=True)
    with server(tmp_path) as client:
        assert client.post(CONSENT, json={"enabled": True}).status_code == 422
        saved = client.post(SAVE, json=TARGET)
        assert saved.is_success and KEY not in saved.text
        ref = {"role": "target", "revision": saved.json()["revision"]}
        assert client.post(SAVE, json=TARGET).status_code == 422
        assert not sent
        rid = client.post("/api/runs", json={"selection": "confirm", "target": "chat"}).json()[
            "ids"
        ][0]
        for _ in range(100):
            run = client.get("/api/runs/" + rid)
            if not run.json()["busy"]:
                break
            time.sleep(0.02)
        assert sent == [("https://api.openai.com/v1/chat/completions", "Bearer " + KEY)]
        assert KEY not in run.text
        assert (
            client.post(
                SAVE, json={**ref, "provider": "ollama", "model": "foo", "key": KEY}
            ).status_code
            == 422
        )
        assert "chat" in client.get("/api/project").json()["targets"]
        assert client.post(
            SAVE, json={"role": "caller", "provider": "ollama", "model": "local"}
        ).is_success
        assert client.post(
            SAVE, json={**TARGET, "role": "judge", "provider": "azure:fixture"}
        ).is_success
    assert all(
        KEY.encode() not in file.read_bytes() for file in tmp_path.rglob("*") if file.is_file()
    )
    with server(tmp_path) as client:
        p = client.get("/api/project")
        assert KEY not in p.text and "chat" in p.json()["targets"]
        assert p.json()["caller"]["host"] == "127.0.0.1"
        assert p.json()["judge"]["host"] == "fixture.openai.azure.com"
        rid = client.post("/api/runs", json={"selection": "confirm", "manual": True}).json()["ids"][
            0
        ]
        assert "finish" in client.post(REMOVE, json=ref).text
        client.post("/api/runs/" + rid + "/cancel", json={})
    monkeypatch.setenv("STUDIO_TARGET_URL", "ollama")
    monkeypatch.setenv("STUDIO_TARGET_MODEL", "operator")
    with server(tmp_path) as client:
        p = client.get("/api/project").json()
        assert "target" in p["managed_roles"] and "operator" in p["targets"]["chat"]["version"]
        assert client.post(SAVE, json=TARGET | ref).status_code == 422
        assert client.post(REMOVE, json=ref).is_success
        assert "operator" in client.get("/api/project").json()["targets"]["chat"]["version"]


def test_plaintext_requires_opt_in_and_migrates(tmp_path, monkeypatch):
    root = tmp_path / "lab"
    init(root, plaintext=True)
    db = root / ".agent-studio" / storage.DATABASE
    with server(root) as c:
        assert not c.get("/api/project").json()["credentials_enabled"]
        assert c.post(SAVE, json=TARGET, headers=PLAIN).status_code == 422
        assert c.post(CONSENT, json={"enabled": "yes"}).status_code == 422
        assert c.post(CONSENT, json={"enabled": True}).is_success
        assert c.post(SAVE, json=TARGET).status_code == 422
        saved = c.post(SAVE, json=TARGET, headers=PLAIN)
        assert saved.is_success and KEY not in saved.text
        assert c.post(CONSENT, json={"enabled": False}).status_code == 422
    assert KEY.encode() in db.read_bytes()
    with server(root) as c:
        assert "chat" in c.get("/api/project").json()["targets"]
        assert c.post(
            REMOVE, json={"role": "target", "revision": saved.json()["revision"]}
        ).is_success
        assert c.post(CONSENT, json={"enabled": False}).is_success
        assert not c.get("/api/project").json()["credentials_enabled"]
        assert KEY.encode() not in db.read_bytes()
        assert c.post(CONSENT, json={"enabled": True}).is_success
        assert c.post(SAVE, json=TARGET, headers=PLAIN).is_success
    assert KEY.encode() in db.read_bytes()
    monkeypatch.setenv("STUDIO_KEY_STORE", "passphrase")
    monkeypatch.setattr(storage.getpass, "getpass", lambda _: "migration passphrase")
    storage.encrypt(root, tmp_path / "old")
    assert KEY.encode() not in db.read_bytes()
    with server(root) as c:
        p = c.get("/api/project")
        assert p.json()["encrypted"] and "chat" in p.json()["targets"] and KEY not in p.text


def test_bad_settings_never_echo_input(tmp_path):
    init(tmp_path)
    with server(tmp_path) as c:
        for provider in (
            "plugin:test",
            "file:///tmp/models",
            "http://127.0.0.1:1@host/v1",
            "http://@host/v1",
            "http://127.0.0.1:8080/v1?" + KEY,
            "http://model.local/v1?",
            "https://model.local/v1#",
            "http://model.local\\v1",
            "http://model.local/\nv1",
            "http:///v1",
            "wyoming://example.com:99",
            "http://127.0.0.1:99999",
            "http://model.local:0",
            "http://model.local:/v1",
            "http://[" + KEY + "]/v1",
        ):
            for role in ("judge", "stt"):
                r = c.post(SAVE, json={**TARGET, "role": role, "provider": provider})
                assert r.status_code == 422 and KEY not in r.text
        assert c.post(SAVE, json=TARGET | {"key": KEY * 600}).status_code == 413
        assert c.get("/api/project").json()["integrations"] == {}


@pytest.mark.parametrize(
    ("endpoint", "host", "key"),
    [
        ("http://10.0.0.42:8011/v1", "10.0.0.42", KEY),
        ("https://inference.mesh.test/team/models/v1/", "inference.mesh.test", ""),
        ("http://[fd12::3]:8011", "fd12::3", ""),
    ],
)
async def test_custom_judge_runs_with_saved_endpoint(tmp_path, monkeypatch, endpoint, host, key):
    sent = []

    async def reply(self, request):
        sent.append((str(request.url), request.headers.get("authorization")))
        assert json.loads(request.content)["model"] == "sample"
        judgment = {"outcome": "pass", "reason": "Gave the appointment time.", "evidence": [2]}
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(judgment)}}]}
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reply)
    init(tmp_path, examples=True)
    with server(tmp_path) as client:
        saved = client.post(
            SAVE, json={**TARGET, "role": "judge", "provider": endpoint, "key": key}
        )
        assert saved.is_success and KEY not in saved.text
        assert not sent
    path = tmp_path / "studio.yaml"
    project = yaml.safe_load(path.read_text())
    project["scenarios"][1]["checks"][0]["kind"] = "judge"
    path.write_text(yaml.safe_dump(project))
    w = Workspace(tmp_path)
    try:
        project = w.project()
        assert project["integrations"]["judge"]["provider"] == endpoint
        assert project["judge"]["host"] == host
        assert KEY not in json.dumps(project)
        (run_id,) = w.launch("confirm", "", None, False, None)
        await w.jobs[run_id]
        run = w.get(run_id)
        assert run["verdict"] == "pass" and KEY not in json.dumps(run)
        assert sent == [
            (endpoint.rstrip("/") + "/chat/completions", f"Bearer {key}" if key else None)
        ]
    finally:
        await w.stop()


@pytest.mark.parametrize(
    ("role", "endpoint", "route"),
    [
        ("tts", "https://speech.mesh.test/synthesis/v1/", "/audio/speech"),
        ("stt", "http://192.168.1.20:8080/recognition/v1", "/audio/transcriptions"),
    ],
)
async def test_custom_speech_profiles_reopen(tmp_path, monkeypatch, role, endpoint, route):
    init(tmp_path)
    with server(tmp_path) as client:
        setting = {**TARGET, "role": role, "provider": endpoint}
        if role == "tts":
            setting["voice"] = "sample-voice"
        saved = client.post(SAVE, json=setting)
        assert saved.is_success and KEY not in saved.text
    w = Workspace(tmp_path)
    try:
        for name, value in w.active[role].environment(role).items():
            monkeypatch.setenv(name, value)

        def reply(request):
            assert str(request.url) == endpoint.rstrip("/") + route
            assert request.headers["authorization"] == f"Bearer {KEY}"
            if role == "tts":
                return httpx.Response(200, content=b"fixture audio")
            return httpx.Response(200, json={"text": "fixture transcript"})

        transport = httpx.MockTransport(reply)
        if role == "tts":
            assert (await synthesize("Thursday", transport)).read() == b"fixture audio"
        else:
            assert await transcribe(b"fixture audio", transport) == "fixture transcript"
    finally:
        await w.stop()


async def test_speech_roles_feed_vapi_and_recover(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    from agent_studio.integrations import Integration, IntegrationRef
    from agent_studio.providers import Account

    async def verify(self):
        pass

    monkeypatch.setattr(Account, "verify", verify)
    init(tmp_path)
    w = Workspace(tmp_path)
    try:
        w.change_integration(Integration(role="tts", provider="deepgram", model="aura", key=KEY))
        stt = w.change_integration(
            Integration(role="stt", provider="http://127.0.0.1:8080/v1", model="whisper")
        )
        await w.save_account(
            Account(
                provider="vapi",
                name="qa",
                key="example",
                org_id="org",
                assistant_id="agent",
                voice=True,
            )
        )
        assert w.speech["vapi-voice.qa"]["tts"]["default"].key.get_secret_value() == KEY
        assert KEY not in str(w.project())
        assert not w.project()["settings_issues"]
        adapter = w.registry["vapi-voice.qa"]
        await w.recheck_settings()
        assert w.registry["vapi-voice.qa"] is adapter
        w.change_integration(IntegrationRef(role="stt", revision=stt["revision"]))
        assert "vapi-voice.qa" not in w.registry and "vapi.qa" in w.registry
        issues = " ".join(w.project()["settings_issues"])
        assert (
            "vapi.qa" in issues and "Reply transcription" in issues and "Caller voice" not in issues
        )
        w.change_integration(Integration(role="stt", provider="wyoming://127.0.0.1:10300"))
        assert "vapi-voice.qa" in w.registry
        assert not w.project()["settings_issues"]
    finally:
        await w.stop()


def test_browser_launch_rejects_stale_recipient_and_preserves_retries(tmp_path):
    init(tmp_path, examples=True)
    with server(tmp_path) as c:
        p = c.get("/api/project").json()
        params = {
            "selection": "reschedule",
            "revision": p["revision"],
            "integration_revision": p["integration_revision"],
            "key": "original",
        }
        first = c.post("/api/runs", json=params)
        assert first.is_success
        rid = first.json()["ids"][0]
        for _ in range(100):
            if not c.get("/api/runs/" + rid).json()["busy"]:
                break
            time.sleep(0.02)
        assert c.post(SAVE, json=TARGET).is_success
        assert c.post("/api/runs", json=params).json() == first.json()
        stale = c.post("/api/runs", json={**params, "key": "new", "target": "chat"})
        assert stale.status_code == 422 and "Integrations changed" in stale.text


def test_native_apple_issue_does_not_block_hosted_transcription(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    monkeypatch.setenv("STUDIO_PIPECAT_URL", "ws://127.0.0.1:1234")
    monkeypatch.setenv("STUDIO_TTS_URL", "apple")
    monkeypatch.setenv("STUDIO_STT_URL", "apple")
    monkeypatch.setenv("STUDIO_STT_PROFILES", "hosted")
    monkeypatch.setenv("STUDIO_STT_HOSTED_URL", "https://apple")
    monkeypatch.setenv("STUDIO_STT_HOSTED_MODEL", "whisper")
    monkeypatch.setattr("agent_studio.workspace._apple_helper", lambda: (None, "Missing helper"))
    monkeypatch.setattr(Workspace, "schedule", lambda self, run, work: work.close())
    init(tmp_path, examples=True)
    with server(tmp_path) as client:
        project = client.get("/api/project").json()
        native, hosted = project["targets"]["pipecat-speech"]["speech"]["stt"]
        assert native["provider"] == hosted["provider"] == "apple"
        assert native["launch_issue"] == "Missing helper"
        assert "launch_issue" not in hosted
        body = {"selection": "confirm", "target": "pipecat-speech"}
        assert client.post("/api/runs", json=body).status_code == 422
        assert client.post("/api/runs", json={**body, "stt": "hosted"}).status_code == 202


def test_restored_apple_recognition_can_be_replaced(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    pytest.importorskip("pipecat")
    from agent_studio import apple

    monkeypatch.setenv("STUDIO_PIPECAT_URL", "ws://127.0.0.1:1234")
    monkeypatch.setenv("STUDIO_TTS_URL", "apple")
    monkeypatch.setattr(apple, "build", lambda: "test-helper")
    init(tmp_path, examples=True)
    with server(tmp_path) as client:
        saved = client.post(SAVE, json={"role": "stt", "provider": "apple"}).json()

    def unavailable():
        raise ValueError("missing tools")

    monkeypatch.setattr(apple, "build", unavailable)
    monkeypatch.setattr("agent_studio.transcription._listening", AsyncMock(return_value=False))
    with server(tmp_path) as client:
        project = client.get("/api/project").json()
        assert project["speech_issue"] and project["settings_issues"] == [project["speech_issue"]]
        r = client.post("/api/runs", json={"selection": "confirm", "target": "pipecat-speech"})
        assert r.status_code == 422 and "Apple recognition unavailable" in r.text
        monkeypatch.setattr(apple, "build", lambda: "repaired-helper")
        assert client.get("/api/project").json()["speech_issue"]
        assert not client.get("/api/project?settings=true").json()["settings_issues"]
        monkeypatch.setattr(apple, "build", unavailable)
        assert client.get("/api/project?settings=true").json()["speech_issue"]
        fixed = client.post(
            SAVE,
            json={
                "role": "stt",
                "revision": saved["revision"],
                "provider": "wyoming://127.0.0.1:10300",
            },
        )
        updated = client.get("/api/project").json()
        assert fixed.is_success and not updated["speech_issue"]
        assert len(updated["settings_issues"]) == 1 and "Wyoming" in updated["settings_issues"][0]


def test_apple_setup_leaves_other_requests_responsive(tmp_path, monkeypatch):
    from threading import Event, Thread

    building, release = Event(), Event()

    def build():
        building.set()
        assert release.wait(10)
        return "helper", None

    monkeypatch.setattr("agent_studio.workspace._apple_helper", build)
    monkeypatch.setenv("STUDIO_JUDGE_URL", "openai")
    monkeypatch.setenv("STUDIO_JUDGE_MODEL", "test")
    monkeypatch.setenv("STUDIO_JUDGE_KEY_SOURCE", "workspace")
    init(tmp_path, examples=True)
    with server(tmp_path) as client:
        saved = []
        body = {"role": "stt", "provider": "apple"}
        save = Thread(target=lambda: saved.append(client.post(SAVE, json=body)))
        save.start()
        try:
            assert building.wait(5)
            assert client.get("/api/runs").is_success and not saved
            # Polling must not wait for the build. Changing a key must not discard it.
            assert "Preparing" in client.get("/api/project").json()["speech_issue"]
            key = {"role": "judge", "provider": "openai", "key": "fixture"}
            assert client.post("/api/inference-keys", json=key).is_success
        finally:
            release.set()
            save.join(10)
        assert saved[0].is_success
        assert not client.get("/api/project").json()["speech_issue"]


def test_failed_apple_setup_builds_once_and_keeps_its_reason(tmp_path, monkeypatch):
    builds = []

    def build():
        builds.append(1)
        return None, "Missing helper"

    monkeypatch.setattr("agent_studio.workspace._apple_helper", build)
    init(tmp_path, examples=True)
    with server(tmp_path) as client:
        saved = client.post(SAVE, json={"role": "stt", "provider": "apple"})
        assert saved.is_success
    builds.clear()
    w = Workspace(tmp_path)
    try:
        assert len(builds) == 1 and w.speech_issue == "Missing helper"
        w._check_speech()
        assert w.speech_issue == "Missing helper"
    finally:
        w.resources.close()
    builds.clear()
    with server(tmp_path):
        assert len(builds) == 1
