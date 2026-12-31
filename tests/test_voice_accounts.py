"""Named voice targets use account credentials only for the selected service."""

import os
from importlib.util import find_spec

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_studio import cli, providers
from agent_studio.api import create_app
from agent_studio.voice_worker import PcmCall, VoiceProcess
from agent_studio.workspace import Workspace, init

ELEVEN = {"provider": "elevenlabs", "name": "qa", "key": "private-eleven"}
OPENAI = {
    "provider": "openai-realtime",
    "name": "qa",
    "key": "private-openai",
    "model": "gpt-realtime-mini",
    "output_voice": "marin",
    "instructions": "Private fictional appointment desk.",
}


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    for name in tuple(os.environ):
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)
    for name, value in {
        "STT_URL": "http://127.0.0.1:19025",
        "STT_MODEL": "speech",
        "TTS_URL": "http://127.0.0.1:19026",
        "TTS_MODEL": "speaker",
        "TTS_VOICE": "test",
    }.items():
        monkeypatch.setenv("STUDIO_" + name, value)
    calls = []

    async def handle(self, request):
        assert request.method == "GET"
        assert request.headers["accept-encoding"] == "identity"
        calls.append(request)
        if request.url.host == "api.elevenlabs.io":
            assert "authorization" not in request.headers
            assert request.url.path == "/v1/convai/agents"
            second = request.url.params.get("cursor") == "next"
            agent = {
                "agent_id": "second" if second else "first",
                "name": "Sales" if second else "Booking",
            }
            return httpx.Response(
                200,
                json={
                    "agents": [agent, {"archived": True, "agent_id": "gone"}],
                    "next_cursor": "next",
                    "has_more": not second,
                },
            )
        assert request.url == "https://api.openai.com/v1/models"
        assert "xi-api-key" not in request.headers
        if request.headers["authorization"] == "Bearer rejected-secret":
            return httpx.Response(401, json={"error": "rejected-secret"})
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": v}
                    for v in (
                        "gpt-realtime-mini",
                        "gpt-realtime-2.1",
                        "gpt-realtime-2.1-mini",
                        "gpt-4o",
                        "gpt-realtime-translate",
                        "gpt-realtime-whisper",
                        "gpt-realtime-mini-2025-12-15",
                        "gpt-realtime?bad",
                        "gpt-realtime-２",
                    )
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    init(tmp_path, examples=True)
    return calls


def serve(root):
    return TestClient(create_app(root), base_url="http://127.0.0.1")


async def test_voice_accounts_round_trip(tmp_path, accounts):
    pytest.importorskip("pipecat")
    with serve(tmp_path) as client:
        eleven = client.post("/api/accounts", json=ELEVEN)
        assert eleven.is_success, eleven.text
        assert eleven.json()["catalog_count"] == 2
        assert eleven.json()["voice"]
        assert len(accounts) == 2 and all(
            r.headers["xi-api-key"] == ELEVEN["key"] for r in accounts
        )
        rt = client.post("/api/accounts", json=OPENAI)
        assert rt.is_success, rt.text
        assert rt.json()["model"] == OPENAI["model"]
        assert rt.json()["output_voice"] == "marin"
        assert (
            len(accounts) == 3 and accounts[-1].headers["authorization"] == "Bearer private-openai"
        )
        project = client.get("/api/project")
        for secret in (ELEVEN["key"], OPENAI["key"], OPENAI["instructions"], "gone"):
            assert secret not in project.text + eleven.text + rt.text
        assert "first" not in str(eleven.json()["targets"])
        targets = project.json()["targets"]
        ids = eleven.json()["targets"] + rt.json()["targets"]
        assert len(ids) == 3 and len(set(ids)) == 3
        assert all(targets[k]["mode"] == "audio" and targets[k]["speech"]["tts"] for k in ids)
        assert [targets[k]["label"] for k in ids[:2]] == ["Booking", "Sales"]
        assert ids[2].startswith("openai-realtime.qa.")
    w = Workspace(tmp_path)
    try:
        assert len(accounts) == 3
        for target, agent in zip(ids[:2], ["first", "second"], strict=True):
            call = w.registry[target].factory()
            assert call.elevenlabs_agent == agent
            assert call.agent_key == ELEVEN["key"] and not call.socket_key
        session = w.registry[ids[2]].factory()
        assert session.socket_key == OPENAI["key"]
        assert session.url == "wss://api.openai.com/v1/realtime?model=gpt-realtime-mini"
        assert session.socket_settings["session"]["instructions"] == OPENAI["instructions"]
        assert session.socket_settings["session"]["tools"] == []
    finally:
        await w.stop()


async def test_realtime_list_rotate_and_remove(tmp_path, accounts):
    with serve(tmp_path) as client:
        path = "/api/accounts/realtime-models"
        choices = client.post(path, json={"key": OPENAI["key"]})
        assert choices.is_success, choices.text
        assert [row["id"] for row in choices.json()["models"]] == [
            "gpt-realtime-2.1",
            "gpt-realtime-2.1-mini",
            "gpt-realtime-mini",
            "gpt-realtime-mini-2025-12-15",
        ]
        assert not client.get("/api/project").json()["accounts"]
        saved = client.post("/api/accounts", json=OPENAI).json()
        ref = {"provider": OPENAI["provider"], "name": "qa", "revision": saved["revision"]}
        assert client.post(path, json={"account": ref}).is_success
        assert accounts[-1].headers["authorization"] == "Bearer private-openai"
        before = len(accounts)
        for bad in (dict(ref, provider="elevenlabs"), dict(ref, revision="0" * 32)):
            assert client.post(path, json={"account": bad}).is_client_error
        assert len(accounts) == before
        edit = dict(ref, model=OPENAI["model"], output_voice="cedar")
        denied = client.post("/api/accounts", json=dict(edit, key="rejected-secret"))
        assert denied.is_client_error and "rejected-secret" not in denied.text
        assert client.get("/api/project").json()["accounts"] == [saved]
        response = client.post("/api/accounts", json=dict(edit, key="rotated-secret"))
        assert response.is_success and "rotated-secret" not in response.text
        assert not set(saved["targets"]).intersection(client.get("/api/project").json()["targets"])
        assert accounts[-1].headers["authorization"] == "Bearer rotated-secret"
        assert client.post(path, json={"account": ref}).is_client_error
        ref["revision"] = response.json()["revision"]
        refreshed = client.post("/api/accounts/refresh", json=ref)
        assert refreshed.is_success
        assert refreshed.json()["targets"] == response.json()["targets"]
        ref["revision"] = refreshed.json()["revision"]
    w = Workspace(tmp_path)
    try:
        account = w._saved_account(providers.AccountRef(**ref))
        assert account.instructions.get_secret_value() == OPENAI["instructions"]
        assert account.output_voice == "cedar"
    finally:
        await w.stop()
    with serve(tmp_path) as client:
        assert client.post("/api/accounts/remove", json=ref).is_success
        assert client.post(path, json={"account": ref}).is_client_error
        assert not client.get("/api/project").json()["accounts"]


def test_realtime_instruction_byte_limit(tmp_path, accounts):
    with serve(tmp_path) as client:
        prompt = "A" + "\f" * 65535
        saved = client.post("/api/accounts", json=dict(OPENAI, instructions=prompt))
        assert saved.is_success and "instructions" not in saved.text
        for body in (
            dict(OPENAI, name="other", instructions=prompt[:-1] + "é"),
            dict(ELEVEN, key="x" * 9000),
        ):
            assert client.post("/api/accounts", json=body).status_code == 413
        assert (
            client.post(
                "/api/accounts",
                content=b" " * 8192 + b'{"provider":"elevenlabs","name":"qa","key":"test"}',
                headers={"Content-Type": "application/json"},
            ).status_code
            == 413
        )
        assert len(accounts) == 1


def test_realtime_read_uses_only_the_selected_account(tmp_path, accounts):
    with serve(tmp_path) as client:
        first = client.post("/api/accounts", json=OPENAI).json()
        second = client.post(
            "/api/accounts", json=dict(OPENAI, name="backup", key="second-project")
        ).json()
        ref = {"provider": OPENAI["provider"], "name": "qa", "revision": first["revision"]}
        path = "/api/accounts/realtime-models"
        count = len(accounts)
        for bad in (
            {"account": dict(ref, name="backup")},
            {"account": ref, "key": "override"},
            {"account": ref, "url": "https://example.org"},
        ):
            assert client.post(path, json=bad).is_client_error
        assert len(accounts) == count
        assert client.post(path, json={"account": ref}).is_success
        assert accounts[-1].headers["authorization"] == "Bearer private-openai"
        assert client.post(
            path, json={"account": dict(ref, name="backup", revision=second["revision"])}
        ).is_success
        assert accounts[-1].headers["authorization"] == "Bearer second-project"


def test_voice_account_validation(tmp_path, accounts):
    with serve(tmp_path) as client:
        for data in [
            dict(OPENAI, instructions=" "),
            dict(OPENAI, model="../bad"),
            dict(OPENAI, output_voice="not-a-voice"),
            dict(OPENAI, agent_id="wrong"),
            dict(ELEVEN, instructions="secret-prompt"),
            dict(ELEVEN, org_id="wrong"),
            dict(ELEVEN, agent_id="wrong"),
            dict(OPENAI, endpoint="https://example.org"),
            dict(ELEVEN, key="bad key"),
        ]:
            result = client.post("/api/accounts", json=data)
            assert result.is_client_error
            assert data["key"] not in result.text and "secret-prompt" not in result.text
        assert not accounts
        absent = client.post("/api/accounts", json=dict(OPENAI, model="gpt-realtime"))
        assert absent.is_client_error and "model" in absent.text.lower()
        assert not client.get("/api/project").json()["accounts"]
        supported = client.post("/api/accounts", json=dict(OPENAI, model="gpt-realtime-2.1-mini"))
        assert supported.is_success and supported.json()["model"] == "gpt-realtime-2.1-mini"


@pytest.mark.parametrize(("opening", "version"), [("", None), ("Hello!", "agtvrsn_123")])
async def test_elevenlabs_checks_current_opening(monkeypatch, opening, version):
    selected = "agent_safe"
    config = {
        "agent": {"first_message": opening},
        "asr": {"user_input_audio_format": "pcm_16000"},
        "tts": {"agent_output_audio_format": "pcm_16000"},
    }
    if version:
        config["conversation"] = {"client_events": ["audio", "agent_response_complete"]}
    agent = {"agent_id": selected, "conversation_config": config, "version_id": version}
    calls = []

    async def handle(self, request):
        assert request.headers["xi-api-key"] == ELEVEN["key"]
        assert request.url.host == "api.elevenlabs.io"
        assert request.method == "GET"
        calls.append(request.url.path)
        if request.url.path == f"/v1/convai/agents/{selected}":
            return httpx.Response(200, json=agent)
        assert request.url.path == "/v1/convai/conversation/get-signed-url"
        assert request.url.params["agent_id"] == selected
        assert request.url.params.get("version_id") == version
        return httpx.Response(
            200,
            json={
                "signed_url": f"wss://api.elevenlabs.io/v1/convai/conversation?agent_id={selected}&token=private"
            },
        )

    async def start(session):
        assert session.expect_greeting == bool(opening)
        assert session.url.endswith("token=private")
        assert not session.socket_key

    def attempt():
        return PcmCall(None, 16000, None, ELEVEN["key"], elevenlabs_agent=selected)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    monkeypatch.setattr(VoiceProcess, "start", start)
    await attempt().start()
    assert len(calls) == 2
    for change in (
        {"agent_id": "different"},
        {"archived": True},
        {"platform_settings": {"archived": True}},
        {"platform_settings": None},
        {"conversation_config": {}},
        {"conversation_config": None},
        {"conversation_config": dict(config, conversation=None)},
        {"version_id": "bad&version"},
    ):
        original = agent.copy()
        agent.update(change)
        with pytest.raises(providers.HostedTargetError, match="Cannot verify"):
            await attempt().start()
        agent = original
    config["conversation"] = {"text_only": True}
    with pytest.raises(providers.HostedTargetError, match="text only"):
        await attempt().start()
    for events in (["audio"], ["agent_response_complete"], "audio,agent_response_complete"):
        config["conversation"] = {"client_events": events}
        with pytest.raises(providers.HostedTargetError, match="client events"):
            await attempt().start()
    config["conversation"] = {"text_only": False}
    config["tts"]["agent_output_audio_format"] = "ulaw_8000"
    with pytest.raises(providers.HostedTargetError, match="16 kHz"):
        await attempt().start()
    assert calls.count("/v1/convai/conversation/get-signed-url") == 1


def test_elevenlabs_catalog_failure_preserves_targets(tmp_path, accounts, monkeypatch):
    with serve(tmp_path) as client:
        saved = client.post("/api/accounts", json=ELEVEN).json()
        ref = {"provider": "elevenlabs", "name": "qa", "revision": saved["revision"]}
        count = 0

        async def bad_page(self, request):
            nonlocal count
            count += 1
            assert request.url.host == "api.elevenlabs.io"
            return httpx.Response(
                200,
                json={
                    "agents": [{"agent_id": "other", "name": "private-eleven"}],
                    "next_cursor": "stuck",
                    "has_more": True,
                },
            )

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", bad_page)
        result = client.post("/api/accounts/refresh", json=ref)
        assert result.is_client_error and count == 2
        project = client.get("/api/project")
        assert project.json()["accounts"] == [saved]
        assert ELEVEN["key"] not in project.text + result.text
        assert client.post("/api/accounts/remove", json=ref).is_success
        assert not set(client.get("/api/project").json()["targets"]).intersection(saved["targets"])


def test_voice_only_before_speech_setup(tmp_path, accounts, monkeypatch):
    monkeypatch.delenv("STUDIO_TTS_URL")
    monkeypatch.delenv("STUDIO_TTS_VOICE")
    monkeypatch.delenv("STUDIO_TTS_MODEL")
    with serve(tmp_path) as client:
        for profile in [ELEVEN, OPENAI]:
            saved = client.post("/api/accounts", json=profile)
            assert saved.is_success and not saved.json()["targets"]
        project = client.get("/api/project").json()
        warnings = " ".join(project["settings_issues"])
        assert "Caller voice" in warnings and "no targets" not in warnings
        count = len(accounts)
        response = client.post(
            "/api/integrations",
            json={
                "role": "tts",
                "provider": "http://127.0.0.1:19026",
                "voice": "test",
                "model": "speaker",
            },
        )
        assert response.is_success
        if find_spec("pipecat"):
            assert all(a["targets"] for a in client.get("/api/project").json()["accounts"])
        assert len(accounts) == count


def test_client_import_named_profiles(tmp_path, accounts, monkeypatch):
    with serve(tmp_path) as client:

        def request(method, url, **kwargs):
            return client.request(method, httpx.URL(url).path, json=kwargs["json"])

        monkeypatch.setattr(httpx, "request", request)
        for profile in [ELEVEN, OPENAI]:
            prefix = "STUDIO_" + profile["provider"].upper().replace("-", "_") + "_QA_"
            for field, value in profile.items():
                if field not in {"provider", "name"}:
                    monkeypatch.setenv(prefix + field.upper(), value)
            saved = cli.save_account(profile["provider"], "qa")
            assert profile["key"] not in str(saved) and OPENAI["instructions"] not in str(saved)
            assert saved["voice"] and saved["catalog_loaded"]
