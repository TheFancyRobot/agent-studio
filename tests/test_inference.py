import json
import os

import httpx
import pytest
import yaml

from agent_studio.adapters import configured_model
from agent_studio.evaluation import InferenceError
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
        ("HTTP://model.mesh.test:8000/team/v1", "http://model.mesh.test:8000/team/v1"),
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
        "http://example.com/v1?access_token=fixture",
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
                "persona": "You are scheduling an appointment. You still need to tell the receptionist your preferred time. Say 'Friday at 2 PM please.' Wait for confirmation before ending the call.",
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


def register(monkeypatch, *plugins):
    from types import SimpleNamespace

    def discover(*, group, name):
        assert group == "agent_studio.inference" and name == "fixture"
        return [SimpleNamespace(load=lambda p=p: p) for p in plugins]

    monkeypatch.setattr("agent_studio.adapters.entry_points", discover)
    for role in ("TARGET", "CALLER", "JUDGE"):
        monkeypatch.setenv(f"STUDIO_{role}_URL", "plugin:fixture")
        monkeypatch.setenv(f"STUDIO_{role}_MODEL", role.lower())


async def test_plugin_roles_and_rejudging(tmp_path, monkeypatch):
    from agent_studio.sdk import Inference

    calls = []

    def factory(*, role, model):
        assert model == role.lower()

        async def complete(messages, structured):
            calls.append(role)
            assert structured == (role == "JUDGE")
            if structured:
                reply = json.loads(messages[-1]["content"])["events"][1]
                assert reply["text"] == "Friday"
                return json.dumps({"outcome": "pass", "evidence": [reply["id"]], "reason": "Day"})
            return "Friday" if role == "TARGET" else "Which time?"

        return Inference(complete, "1.2.3")

    register(monkeypatch, factory)
    init(tmp_path, examples=True)
    path = tmp_path / "studio.yaml"
    project = yaml.safe_load(path.read_text())
    item = project["scenarios"][0]
    item.update(
        target="chat",
        turns=["Which day?"],
        persona="Confirm the time.",
        max_turns=2,
        checks=[{"name": "Day", "kind": "judge", "expect": "Says Friday."}],
    )
    path.write_text(yaml.safe_dump(project))
    w = Workspace(tmp_path)
    try:
        (id,) = w.launch(item["id"], "", None, False, None)
        await w.jobs[id]
        run = w.get(id)
        assert run["verdict"] == "pass" and calls == ["TARGET", "CALLER", "TARGET", "JUDGE"]
        assert run["caller"] == {"model": "caller", "plugin": "fixture", "version": "1.2.3"}
        assert run["grades"][0]["policy"]["judge"]["plugin"] == "fixture"
        w.rejudge(id)
        await w.jobs[id]
        assert calls[4:] == ["JUDGE"]
    finally:
        await w.stop()


def test_inference_plugin_operator_selection(monkeypatch):
    from agent_studio.sdk import Inference

    def bad(**kwargs):
        raise RuntimeError("secret")

    for providers in ([], [bad, bad], [bad], [lambda **kw: Inference(bad, "1", api=2)]):
        register(monkeypatch, *providers)
        with pytest.raises(ValueError, match="plugin") as exc:
            configured_model("JUDGE")
        assert "secret" not in str(exc.value)
    monkeypatch.setenv("STUDIO_JUDGE_KEY", "secret")
    with pytest.raises(ValueError, match="Unset"):
        configured_model("JUDGE")


async def test_inference_plugin_rejects_invalid_output(monkeypatch):
    from agent_studio.sdk import Inference

    async def complete(messages, structured):
        messages[0].clear()
        return "  "

    register(monkeypatch, lambda **kw: Inference(complete, "1"))
    original = [{"role": "user", "content": "Test"}]
    with pytest.raises(ValueError, match="plugin failed"):
        await configured_model("CALLER").complete(original)
    assert original[0]["content"] == "Test"


@pytest.mark.parametrize(
    ("role", "failure", "message"),
    [
        ("target", "offline", "Cannot reach the target model"),
        ("target", "corrupt", "Request to the target model failed"),
        ("target", 401, "Target model returned HTTP 401. Check credentials"),
        ("target", 400, "Target model returned HTTP 400. Check the endpoint"),
        ("caller", "timeout", "Caller model timed out"),
        ("caller", 503, "Caller model returned HTTP 503. Check service availability"),
        ("judge", 429, "Judge model returned HTTP 429. Check quota"),
        ("judge", 403, "Judge model returned HTTP 403. Check credentials"),
    ],
)
async def test_role_outage_and_recovery(tmp_path, monkeypatch, role, failure, message):
    calls = []
    for name in ("target", "caller", "judge"):
        monkeypatch.setenv(f"STUDIO_{name.upper()}_URL", "http://127.0.0.1:9000/private-path")
        monkeypatch.setenv(f"STUDIO_{name.upper()}_MODEL", name)
        monkeypatch.setenv(f"STUDIO_{name.upper()}_KEY", "private-token")

    async def respond(self, request, **kwargs):
        name = json.loads(request.content)["model"]
        calls.append((str(request.url), name))
        if name == role and failure:
            if failure == "offline":
                raise httpx.ConnectError("private-response", request=request)
            if failure == "corrupt":
                return httpx.Response(
                    200,
                    request=request,
                    headers={"Content-Encoding": "gzip"},
                    content=b"private-response",
                )
            if failure == "timeout":
                raise httpx.ReadTimeout("private-response", request=request)
            return httpx.Response(failure, request=request, text="private-response")
        text = {
            "caller": "What time?",
            "target": "Friday at noon.",
            "judge": json.dumps({"outcome": "pass", "evidence": [2], "reason": "Friday"}),
        }[name]
        return httpx.Response(
            200, request=request, json={"choices": [{"message": {"content": text}}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    init(tmp_path, examples=True)
    path = tmp_path / "studio.yaml"
    project = yaml.safe_load(path.read_text())
    item = project["scenarios"][0]
    item.update(
        target="chat",
        turns=["Which day?"],
        checks=[{"name": "Day", "kind": "contains", "expect": "Friday"}],
    )
    if role == "caller":
        item.update(persona="Ask for a time.", max_turns=2)
    if role == "judge":
        item["checks"][0]["kind"] = "judge"
    path.write_text(yaml.safe_dump(project))
    w = Workspace(tmp_path)
    try:
        (id,) = w.launch(item["id"], "", None, False, None)
        await w.jobs[id]
        run = w.get(id)
        assert "private-" not in json.dumps(run)
        assert run["execution"] == ("completed" if role == "judge" else "error")
        assert run["verdict"] == ("pass" if role == "caller" else "inconclusive")
        expected = ["target"] + ([role] if role != "target" else [])
        assert calls == [
            ("http://127.0.0.1:9000/private-path/chat/completions", name) for name in expected
        ]
        if role == "judge":
            assert message in run["grades"][0]["attempts"][0]["checks"][0]["reason"]
            failure = None
            calls.clear()
            w.rejudge(id)
            await w.jobs[id]
            updated = w.get(id)
            assert updated["grades"][:-1] == run["grades"] and updated["verdict"] == "pass"
            assert updated["attempts"] == run["attempts"]
            assert [name for _, name in calls] == ["judge"]
        else:
            assert message in run["error"]
    finally:
        await w.stop()


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
async def test_hosted_roles_use_only_their_saved_credentials(tmp_path, monkeypatch, provider):
    from pydantic import SecretStr

    init(tmp_path, examples=True)
    path = tmp_path / "studio.yaml"
    project = yaml.safe_load(path.read_text())
    item = project["scenarios"][0]
    item.update(
        target="chat",
        turns=["Which day?"],
        persona="Confirm the time.",
        max_turns=2,
        checks=[{"name": "Day", "kind": "judge", "expect": "Friday."}],
    )
    path.write_text(yaml.safe_dump(project))
    roles = ("target", "caller", "judge")
    for role in roles:
        monkeypatch.setenv(f"STUDIO_{role.upper()}_URL", provider)
        monkeypatch.setenv(f"STUDIO_{role.upper()}_MODEL", role)
        monkeypatch.setenv(f"STUDIO_{role.upper()}_KEY_SOURCE", "workspace")
    w = Workspace(tmp_path)
    try:
        for role in roles:
            w.change_key(role, provider, "", SecretStr("secret-" + role))
    finally:
        await w.stop()

    requests = []

    async def handle(self, request):
        body = json.loads(request.content)
        role = body["model"]
        requests.append((str(request.url), request.headers, body))
        text = {
            "target": "Friday at noon.",
            "caller": "What time?",
            "judge": json.dumps({"outcome": "pass", "reason": "Day", "evidence": [2]}),
        }[role]
        if provider == "anthropic":
            return httpx.Response(
                200,
                json={
                    "role": "assistant",
                    "stop_reason": "end_turn",
                    "content": [
                        {"type": "thinking", "thinking": "private-draft"},
                        {"type": "text", "text": text},
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"role": "assistant", "content": text}}
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    w = Workspace(tmp_path)
    try:
        (id,) = w.launch(item["id"], "", None, False, None)
        await w.jobs[id]
        original = w.get(id)
        assert original["execution"] == "completed" and original["verdict"] == "pass"
        w.rejudge(id)
        await w.jobs[id]
        run = w.get(id)
        assert len(run["grades"]) == 2 and run["verdict"] == "pass"
        assert "secret-" not in json.dumps([w.project(), run])
        assert "private-draft" not in json.dumps([run, [req[2] for req in requests]])
        assert [b["model"] for _, _, b in requests] == [
            "target",
            "caller",
            "target",
            "judge",
            "judge",
        ]
        for url, headers, body in requests:
            role = body["model"]
            assert headers["authorization"] == "Bearer secret-" + role
            assert "temperature" not in body
            assert "secret-" not in json.dumps(body)
            if provider == "anthropic":
                assert url == "https://api.anthropic.com/v1/messages"
                assert headers["anthropic-version"] == "2026-10-21"
                assert body["max_tokens"] == 512 and "max_completion_tokens" not in body
                assert ("system" in body) == (role != "target")
                assert body["messages"][0]["role"] == "user"
                assert ("output_config" in body) == (role == "judge")
                if role == "judge":
                    fmt = body["output_config"]["format"]
                    assert fmt["type"] == "json_schema"
                    assert set(fmt["schema"]["required"]) == {"outcome", "reason", "evidence"}
            else:
                assert url == "https://api.openai.com/v1/chat/completions"
                assert "anthropic-version" not in headers
                assert body["max_completion_tokens"] == 512 and "max_tokens" not in body
                assert body.get("response_format") == (
                    {"type": "json_object"} if role == "judge" else None
                )
        assert "temperature" not in run["grades"][0]["policy"]["judge"]
        assert [m["role"] for m in requests[2][2]["messages"]] == ["user", "assistant", "user"]
    finally:
        await w.stop()


@pytest.mark.parametrize(
    ("provider", "reason", "extra"),
    [
        ("openai", "stop", {"refusal": "No"}),
        ("openai", "tool_calls", {}),
        ("openai", None, {}),
        ("openai", "stop", {"role": "user"}),
        ("anthropic", "max_tokens", {}),
        ("anthropic", "refusal", {}),
        ("anthropic", "end_turn", {"role": "user"}),
        ("anthropic", "end_turn", {"type": "tool_use"}),
    ],
)
async def test_hosted_incomplete_or_refused_turn(monkeypatch, provider, reason, extra):
    monkeypatch.setenv("STUDIO_TARGET_URL", provider)
    monkeypatch.setenv("STUDIO_TARGET_MODEL", "fixture")
    monkeypatch.setenv("STUDIO_TARGET_KEY", "fixture-key")

    async def send(self, request, **kwargs):
        if provider == "openai":
            reply = {
                "choices": [
                    {
                        "finish_reason": reason,
                        "message": {"role": "assistant", "content": "Friday", **extra},
                    }
                ]
            }
        else:
            reply = {
                "role": extra.get("role", "assistant"),
                "stop_reason": reason,
                "content": [
                    {"type": "text", "text": "Friday"},
                    {"type": extra.get("type", "text"), "text": "at noon"},
                ],
            }
        return httpx.Response(200, request=request, json=reply)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(ValueError):
        await configured_model("TARGET").complete([{"role": "user", "content": "Day?"}])


@pytest.mark.parametrize("role", ["TARGET", "CALLER", "JUDGE"])
@pytest.mark.parametrize(
    "content",
    [
        None,
        {},
        ["private"],
        [{"type": "text"}],
        [{"type": "text", "text": 17}],
        [{"type": "text", "text": "private\ud800reply"}],
        [{"type": "text", "text": "private"}, None],
        [{"type": "thinking", "thinking": "private"}],
        "invalid-json",
        "invalid-envelope",
    ],
)
async def test_malformed_anthropic_reply_preserves_role(monkeypatch, role, content):
    monkeypatch.setenv(f"STUDIO_{role}_URL", "anthropic")
    monkeypatch.setenv(f"STUDIO_{role}_MODEL", "fixture")
    monkeypatch.setenv(f"STUDIO_{role}_KEY", "private-key")

    async def send(self, request, **kwargs):
        if content == "invalid-json":
            return httpx.Response(200, request=request, text="private")
        body = (
            []
            if content == "invalid-envelope"
            else {"role": "assistant", "stop_reason": "end_turn", "content": content}
        )
        return httpx.Response(200, request=request, content=json.dumps(body))

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(InferenceError) as error:
        await configured_model(role).complete([{"role": "user", "content": "Day?"}])
    assert (
        str(error.value)
        == f"Incomplete or invalid reply from the {role.lower()} model. Check the model and response format."
    )
