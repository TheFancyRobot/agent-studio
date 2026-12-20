import json
import os

import httpx
import pytest
import yaml

from agent_studio.adapters import configured_model
from agent_studio.workspace import Workspace, init


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in os.environ.copy():
        if name.startswith("STUDIO_"):
            monkeypatch.delenv(name)


@pytest.mark.parametrize(
    ("endpoint", "base"),
    [
        ("ollama", "http://127.0.0.1:11434/v1"),
        ("http://localhost:8000/v1/", "http://localhost:8000/v1"),
        ("synthetic", "https://api.synthetic.new/openai/v1"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai"),
        ("azure:demo-1", "https://demo-1.openai.azure.com/openai/v1"),
        ("bedrock:us-west-2", "https://bedrock-runtime.us-west-2.amazonaws.com/openai/v1"),
    ],
)
async def test_model_contract(endpoint, base, monkeypatch):
    secret = "fixture-key"
    monkeypatch.setenv("STUDIO_JUDGE_URL", endpoint)
    monkeypatch.setenv("STUDIO_JUDGE_MODEL", "hf:example/test")
    if endpoint != "ollama":
        monkeypatch.setenv("STUDIO_JUDGE_KEY", secret)
    model = configured_model("JUDGE")
    assert configured_model("CALLER") is None
    assert secret not in repr(model) + model.model_dump_json() + json.dumps(model.identity())

    async def send(self, request, **kwargs):
        assert str(request.url) == base + "/chat/completions"
        assert request.method == "POST"
        if endpoint == "ollama":
            assert "Authorization" not in request.headers and "api-key" not in request.headers
        elif endpoint.startswith("azure:"):
            assert request.headers["api-key"] == secret and "Authorization" not in request.headers
        else:
            assert (
                request.headers["Authorization"] == "Bearer " + secret
                and "api-key" not in request.headers
            )
        assert json.loads(request.content) == {
            "model": "hf:example/test",
            "messages": [{"role": "user", "content": "test"}],
            "temperature": 0,
            "max_tokens": 512,
            "response_format": {"type": "json_object"},
        }
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [{"message": {"content": '  {"ok":true}  '}, "finish_reason": "stop"}]
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    assert (
        await model.complete([{"role": "user", "content": "test"}], structured=True)
        == '{"ok":true}'
    )


@pytest.mark.parametrize(
    "url",
    [
        "ollma",
        "synthetic",
        "azure:other.test/",
        "bedrock:us-east-1.evil",
        "gemini",
        "azure:demo",
        "bedrock:us-east-1",
        "http://example.com/v1",
        "https://user:secret@example.com/v1",
    ],
)
def test_reject_misconfigured_models(monkeypatch, url):
    monkeypatch.setenv("STUDIO_TARGET_URL", url)
    monkeypatch.setenv("STUDIO_TARGET_MODEL", "hf:demo")
    with pytest.raises(ValueError):
        configured_model("TARGET")


def test_ollama_does_not_forward_a_provider_key(monkeypatch):
    monkeypatch.setenv("STUDIO_TARGET_URL", "ollama")
    monkeypatch.setenv("STUDIO_TARGET_MODEL", "local")
    monkeypatch.setenv("STUDIO_TARGET_KEY", "fixture")
    with pytest.raises(ValueError, match="Unset STUDIO_TARGET_KEY"):
        configured_model("TARGET")


def test_synthetic_requires_full_identifier(monkeypatch):
    monkeypatch.setenv("STUDIO_TARGET_URL", "synthetic")
    monkeypatch.setenv("STUDIO_TARGET_KEY", "fixture")
    with pytest.raises(ValueError, match="STUDIO_TARGET_MODEL"):
        configured_model("TARGET")
    monkeypatch.setenv("STUDIO_TARGET_MODEL", "example")
    with pytest.raises(ValueError, match="hf:"):
        configured_model("TARGET")


@pytest.mark.parametrize("finish", ["length", "content_filter"])
async def test_truncated_completions_do_not_become_evidence(monkeypatch, finish):
    monkeypatch.setenv("STUDIO_CALLER_URL", "ollama")
    monkeypatch.setenv("STUDIO_CALLER_MODEL", "local")

    async def send(self, request, **kwargs):
        assert "Authorization" not in request.headers
        assert "response_format" not in json.loads(request.content)
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"content": "Friday"}, "finish_reason": finish}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(ValueError, match="Incomplete"):
        await configured_model("CALLER").complete([{"role": "user", "content": "test"}])


@pytest.mark.skipif(os.getenv("STUDIO_TEST_OLLAMA") != "1", reason="optional local Ollama test")
async def test_ollama_local_roles(tmp_path, monkeypatch):
    for role in ("TARGET", "CALLER", "JUDGE"):
        monkeypatch.setenv(f"STUDIO_{role}_URL", "ollama")
        monkeypatch.setenv(f"STUDIO_{role}_MODEL", "qwen2.5:7b")
    init(tmp_path)
    project = {
        "version": 1,
        "project": "Local test",
        "scenarios": [
            {
                "id": "local",
                "name": "Ask for a time",
                "target": "chat",
                "turns": ["I need to visit on Friday. Please ask me what time works."],
                "persona": "You need an appointment at 2 PM. Your next line is 'Two in the afternoon works for me.'",
                "max_turns": 2,
                "checks": [
                    {
                        "name": "Time",
                        "kind": "judge",
                        "turn": 1,
                        "expect": "The agent asks which time works.",
                    }
                ],
            }
        ],
    }
    (tmp_path / "studio.yaml").write_text(yaml.safe_dump(project))
    w = Workspace(tmp_path)
    try:
        (id,) = w.launch("local", "", None, False, None)
        await w.jobs[id]
        run = w.get(id)
        assert run["execution"] == "completed", run.get("error")
        events = run["attempts"][0]["events"]
        assert [event["kind"] for event in events] == ["caller", "agent", "caller", "agent"]
        check = run["grades"][0]["attempts"][0]["checks"][0]
        assert check["outcome"] == "pass" and events[1]["id"] in check["evidence"], check
    finally:
        await w.stop()
