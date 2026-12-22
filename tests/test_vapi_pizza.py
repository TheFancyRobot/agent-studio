import json
import re
import sys
from pathlib import Path

import httpx
import pytest

from agent_studio.schema import parse
from agent_studio.workspace import Workspace, init
from examples.vapi_pizza import deploy, squad
from examples.vapi_pizza.verify import quotes, verify_call

ACCOUNT = deploy.Account(provider="vapi", name="test", key="fictional-test-key", org_id="studio")


@pytest.fixture
def catalog(monkeypatch):
    db = {"assistant": {}, "squad": {}, "call": {}}

    async def request(self, request):
        assert request.url.host == "api.vapi.ai"
        assert request.headers["authorization"] == "Bearer fictional-test-key"
        kind, _, key = request.url.path[1:].partition("/")
        rows = db[kind]
        if request.method == "POST":
            assert kind in ("assistant", "squad") and not key
            key = f"{kind}-{len(rows)}"
            rows[key] = {**json.loads(request.content), "id": key, "orgId": "studio"}
        else:
            assert request.method == "GET"
        return httpx.Response(200, json=rows[key] if key else list(rows.values()))

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", request)
    return db


def test_preview_is_offline(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["deploy", "--profile", "test"])
    monkeypatch.setenv("STUDIO_VAPI_TEST_KEY", "fictional-test-key")
    deploy.main()
    preview = capsys.readouterr().out
    assert "fictional-test-key" not in preview
    assert [m["assistant"] for m in json.loads(preview)["members"]] == squad.assistants()
    project = parse(Path(squad.__file__).with_name("studio.yaml").read_text())
    assert set(project.suites["pizza"]) == set(project.resolved)
    assert {s.target for s in project.scenarios} == {"select-pizza-squad"}


async def test_saved_profile_retry_and_handoffs(tmp_path, catalog, monkeypatch, capsys):
    monkeypatch.delenv("STUDIO_VAPI_PROFILES", raising=False)
    init(tmp_path)
    studio = Workspace(tmp_path)
    try:
        await studio.save_account(ACCOUNT.model_copy(update={"org_id": ""}))
    finally:
        await studio.stop()
    account = deploy.configured("test", tmp_path)
    sid = await deploy.deploy(account)
    assert await deploy.deploy(account) == sid
    assert len(catalog["assistant"]) == 4 and len(catalog["squad"]) == 1
    members = [catalog["assistant"][m["assistantId"]] for m in catalog["squad"][sid]["members"]]
    assert [a["name"] for a in members] == [squad.HOST, squad.ORDERS, squad.CHECKOUT, squad.KITCHEN]
    for a in members:
        assert not a["artifactPlan"]["recordingEnabled"] and not a["serverMessages"]
        assert not a["artifactPlan"]["videoRecordingEnabled"]
        assert a["monitorPlan"] == {"listenEnabled": False, "controlEnabled": False}
        for tool in a["model"]["tools"]:
            assert tool["type"] in {"handoff", "code"} and "server" not in tool
            if tool["type"] == "handoff":
                dest = tool["destinations"][0]["assistantName"]
                assert dest in {item["name"] for item in members}
                assert tool["function"]["parameters"]["properties"]["destination"]["enum"] == [dest]
    condition = squad.SUBMIT["rejectionPlan"]["conditions"][0]
    assert condition["negate"] and re.match(condition["regex"], "Confirm order.")
    assert not re.match(condition["regex"], "Don't confirm order")
    assert "fictional-test-key" not in capsys.readouterr().out + json.dumps(catalog)
    host = catalog["squad"][sid]["members"][0]
    host["assistant"] = {"firstMessageMode": "assistant-waits-for-user"}
    with pytest.raises(RuntimeError, match="overrides"):
        await deploy.deploy(account)
    del host["assistant"]
    for field in ("credentials", "credentialIds", "observabilityPlan", "transportConfigurations"):
        members[0][field] = ["unexpected"]
        with pytest.raises(RuntimeError, match="integrations"):
            await deploy.deploy(account)
        del members[0][field]
    plan = members[0]["monitorPlan"]
    for field in ("listenEnabled", "controlEnabled"):
        plan[field] = True
        with pytest.raises(RuntimeError, match="monitorPlan"):
            await deploy.deploy(account)
        plan[field] = False
    transcriber = members[0]["transcriber"]
    transcriber["fallbackPlan"] = {"version": 1}
    assert await deploy.deploy(account) == sid
    for group, field, value in (
        ("monitorPlan", "monitorIds", ["extra"]),
        ("voice", "fallbackPlan", {"voices": ["extra"]}),
        ("transcriber", "fallbackPlan", {"transcribers": [{"provider": "deepgram"}]}),
        ("transcriber", "realtimeUrl", "https://example.invalid"),
        ("artifactPlan", "structuredOutputIds", ["extra"]),
        ("analysisPlan", "structuredDataPlan", {"enabled": True}),
    ):
        members[0][group][field] = value
        with pytest.raises(RuntimeError, match="integrations"):
            await deploy.deploy(account)
        del members[0][group][field]
    members[2]["model"]["tools"][0]["async"] = True
    with pytest.raises(RuntimeError, match="integrations"):
        await deploy.deploy(account)
    monkeypatch.setenv("STUDIO_VAPI_PROFILES", "test")
    with pytest.raises(RuntimeError, match="overridden"):
        deploy.configured("test", tmp_path)


async def test_empty_catalog_cannot_confirm_pinned_organization(catalog, monkeypatch):
    monkeypatch.setenv("STUDIO_VAPI_TEST_KEY", "fictional-test-key")
    monkeypatch.setenv("STUDIO_VAPI_TEST_ORG_ID", "studio")
    with pytest.raises(RuntimeError, match="empty catalog"):
        await deploy.deploy(deploy.configured("test", None))
    assert not catalog["assistant"] and not catalog["squad"]


async def test_conflict_does_not_write(catalog):
    catalog["assistant"]["other"] = {"name": squad.HOST, "id": "other", "orgId": "studio"}
    with pytest.raises(RuntimeError, match="Unexpected"):
        await deploy.deploy(ACCOUNT)
    assert list(catalog["assistant"]) == ["other"] and not catalog["squad"]
    catalog["assistant"]["other"]["orgId"] = "other"
    with pytest.raises(ValueError, match="organization"):
        await deploy.deploy(ACCOUNT)


def pricing(cart, result):
    fn = {"name": "price_pizza", "arguments": json.dumps(cart)}
    return [
        {"role": "tool_calls", "toolCalls": [{"id": "cart", "function": fn}]},
        {
            "role": "tool_call_result",
            "toolCallId": "cart",
            "name": "price_pizza",
            "result": json.dumps(result),
        },
    ]


async def test_check_call_is_read_only(catalog):
    catalog["squad"]["demo"] = {"name": squad.SQUAD, "id": "demo", "orgId": "studio"}
    cart = {"pizzas": ["large_pepperoni"], "knots": True, "service": "delivery"}
    price = {
        "ok": True,
        "pizza_cents": 1800,
        "knots_cents": 500,
        "delivery_cents": 400,
        "total_cents": 2700,
        "eta_minutes": 40,
    }
    call = catalog["call"]["order"] = {
        "id": "order",
        "orgId": "studio",
        "squadId": "demo",
        "status": "ended",
        "artifact": {"messages": pricing(cart, price)},
    }
    assert await verify_call(ACCOUNT, "order") == [price]
    call["squadId"] = "different"
    with pytest.raises(ValueError, match="verify"):
        await verify_call(ACCOUNT, "order")
    with pytest.raises(RuntimeError, match="differs"):
        quotes(pricing(cart, {**price, "total_cents": 2300}))
    with pytest.raises(RuntimeError, match="evidence"):
        quotes(pricing(cart, price)[:1])
    with pytest.raises(RuntimeError, match="differs"):
        quotes(pricing({**cart, "pizzas": ["constructor"]}, price))
    messages = pricing(cart, price)
    with pytest.raises(RuntimeError, match="duplicate"):
        quotes([*messages, messages[-1]])
    with pytest.raises(RuntimeError, match="wrong tool"):
        quotes([*messages, {**messages[-1], "name": "take_order"}])
    messages[-1]["toolCallId"] = "unrelated"
    with pytest.raises(RuntimeError, match="Unmatched"):
        quotes(messages)
    assert not catalog["assistant"]


def test_pickup():
    cart = {"pizzas": ["medium_cheese", "large_garden"], "knots": False, "service": "pickup"}
    price = {
        "ok": True,
        "pizza_cents": 3000,
        "knots_cents": 0,
        "delivery_cents": 0,
        "total_cents": 3000,
        "eta_minutes": 20,
    }
    assert quotes(pricing(cart, price)) == [price]
