import httpx
import pytest
from fastapi.testclient import TestClient

from agent_studio.api import create_app
from agent_studio.workspace import init

CATALOG = "/api/integrations/models"
SECRET = "fictional-catalog-key"


@pytest.fixture
def client(tmp_path):
    init(tmp_path)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        yield client


@pytest.mark.parametrize(
    ("role", "provider", "url", "header", "credential", "payload", "model_id"),
    [
        (
            "target",
            "ollama",
            "http://127.0.0.1:11434/v1/models",
            "authorization",
            None,
            {"data": [{"id": "tiny:latest"}]},
            "tiny:latest",
        ),
        (
            "caller",
            "http://10.0.0.42:9000/api/v1/",
            "http://10.0.0.42:9000/api/v1/models",
            "authorization",
            None,
            {"data": [{"id": "gpt-4o-mini-tts"}]},
            "gpt-4o-mini-tts",
        ),
        (
            "tts",
            "https://speech.example.test/v1",
            "https://speech.example.test/v1/models",
            "authorization",
            f"Bearer {SECRET}",
            {"data": [{"id": "caller-voice"}]},
            "caller-voice",
        ),
        (
            "target",
            "openai",
            "https://api.openai.com/v1/models",
            "authorization",
            f"Bearer {SECRET}",
            {
                "data": [
                    {"id": "gpt-4o-mini"},
                    {"id": "gpt-4o-mini-tts"},
                    {"id": "gpt-4o-mini-tts-2025-12-15"},
                    {"id": "gpt-realtime"},
                    {"id": "gpt-4o-realtime-preview"},
                ]
            },
            "gpt-4o-mini",
        ),
        (
            "stt",
            "openai",
            "https://api.openai.com/v1/models",
            "authorization",
            f"Bearer {SECRET}",
            {
                "data": [
                    {"id": "gpt-4o-transcribe"},
                    {"id": "gpt-live-transcribe"},
                    {"id": "gpt-live-transcribe-2026-08-05"},
                    {"id": "gpt-chat"},
                ]
            },
            "gpt-4o-transcribe",
        ),
        (
            "judge",
            "synthetic",
            "https://api.synthetic.new/openai/v1/models",
            "authorization",
            f"Bearer {SECRET}",
            {"data": [{"id": "hf:org/text"}]},
            "hf:org/text",
        ),
        (
            "target",
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/models",
            "x-goog-api-key",
            SECRET,
            {
                "models": [
                    {
                        "name": "models/generate",
                        "displayName": "Generator",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]},
                ]
            },
            "generate",
        ),
        (
            "target",
            "bedrock:us-east-1",
            "https://bedrock.us-east-1.amazonaws.com/foundation-models?byOutputModality=TEXT",
            "authorization",
            f"Bearer {SECRET}",
            {"modelSummaries": [{"modelId": "lab.writer", "modelName": "Writer"}]},
            "lab.writer",
        ),
        (
            "stt",
            "deepgram",
            "https://api.deepgram.com/v1/models",
            "authorization",
            f"Token {SECRET}",
            {
                "stt": [
                    {"canonical_name": "batch", "batch": True},
                    {"canonical_name": "live", "batch": False},
                ]
            },
            "batch",
        ),
        (
            "tts",
            "elevenlabs",
            "https://api.elevenlabs.io/v1/models",
            "xi-api-key",
            SECRET,
            [
                {"model_id": "eleven_voice", "can_do_text_to_speech": True},
                {"model_id": "voice-conversion"},
            ],
            "eleven_voice",
        ),
    ],
)
def test_provider_catalog(
    client, monkeypatch, role, provider, url, header, credential, payload, model_id
):
    async def reply(self, request):
        assert request.method == "GET"
        assert str(request.url) == url
        assert request.headers.get(header) == credential
        assert request.headers.get("accept-encoding") == "identity"
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reply)
    response = client.post(
        CATALOG, json={"role": role, "provider": provider, "key": SECRET if credential else ""}
    )
    assert response.is_success
    data = response.json()
    assert data["status"] == "available"
    assert [model["id"] for model in data["models"]] == [model_id]
    assert SECRET not in response.text
    assert client.get("/api/project").json()["integrations"] == {}


def test_anthropic_catalog_paginates_and_sanitizes_labels(client, monkeypatch):
    seen = []

    async def reply(self, request):
        assert request.url.host == "api.anthropic.com"
        assert request.url.path == "/v1/models"
        assert request.headers["authorization"] == f"Bearer {SECRET}"
        assert request.headers["anthropic-version"]
        seen.append(request.url.params.get("after_id"))
        if len(seen) == 1:
            return httpx.Response(
                200,
                json={
                    "data": [{"id": "second", "display_name": "Second"}],
                    "has_more": True,
                    "last_id": "second",
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "first", "display_name": SECRET},
                    {"id": SECRET},
                    {"id": "bad\nmodel"},
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reply)
    response = client.post(CATALOG, json={"role": "judge", "provider": "anthropic", "key": SECRET})
    assert response.json() == {
        "status": "available",
        "models": [{"id": "first", "name": "first"}, {"id": "second", "name": "Second"}],
    }
    assert seen == [None, "second"]


def test_model_only_edit_reuses_exact_saved_key(client, monkeypatch):
    received = []

    async def reply(self, request):
        received.append(request.headers.get("authorization"))
        assert request.url.host == "models.example.test"
        return httpx.Response(200, json={"data": [{"id": "selected"}]})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reply)
    role = {"role": "target", "provider": "https://models.example.test/v1"}
    saved = client.post("/api/integrations", json={**role, "model": "original", "key": SECRET})
    assert saved.is_success and saved.json()["has_key"] and SECRET not in saved.text
    edit = {**role, "revision": saved.json()["revision"], "use_saved_key": True}
    assert (
        client.post(
            CATALOG, json={**edit, "provider": "https://different.example.test/v1"}
        ).status_code
        == 422
    )
    assert client.post(CATALOG, json={**edit, "revision": "0" * 32}).status_code == 422
    assert not received
    assert client.post(CATALOG, json=edit).json()["models"][0]["id"] == "selected"
    saved = client.post("/api/integrations", json={**edit, "model": "selected"})
    assert saved.is_success and saved.json()["has_key"] and SECRET not in saved.text
    assert client.post(CATALOG, json={**edit, "revision": saved.json()["revision"]}).is_success
    assert received == [f"Bearer {SECRET}"] * 2
    cleared = client.post(
        "/api/integrations",
        json={**role, "model": "selected", "revision": saved.json()["revision"]},
    )
    assert cleared.is_success and not cleared.json()["has_key"]


def test_catalog_safe_failures_do_not_follow_redirects(client, monkeypatch):
    requests = []

    async def reply(self, request):
        requests.append(str(request.url))
        path = request.url.path
        if path == "/redirect/models":
            return httpx.Response(307, headers={"Location": "https://other.example.test/"})
        if path == "/missing/models":
            return httpx.Response(404, text=SECRET)
        if path == "/bad/models":
            return httpx.Response(200, text=SECRET)
        return httpx.Response(403, text=SECRET)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reply)
    for path in ("redirect", "missing", "bad", "denied"):
        response = client.post(
            CATALOG,
            json={
                "role": "target",
                "provider": f"https://fixture.example.test/{path}",
                "key": SECRET,
            },
        )
        assert SECRET not in response.text
        if path == "missing":
            assert response.json() == {"status": "unsupported", "models": []}
        else:
            assert response.status_code == 422
    assert len(requests) == 4 and all("fixture.example.test" in url for url in requests)
    for provider, expected in (
        ("openai", "needs_key"),
        ("azure:my-resource", "unsupported"),
        ("file:///etc", None),
    ):
        response = client.post(CATALOG, json={"role": "target", "provider": provider})
        if expected:
            assert response.json() == {"status": expected, "models": []}
        else:
            assert response.status_code == 422
    assert len(requests) == 4
