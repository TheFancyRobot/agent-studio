import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from agent_studio.plugins import RolePlugin
from agent_studio.workspace import Workspace, init


@pytest.fixture
async def launch(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        first, second = w.launch("booking", "private-ref", None, False, None)
        with pytest.raises(ValueError, match="Wait for every"):
            await w.preview_report(first)
        await asyncio.gather(*w.jobs.values())
        yield w, first, second
    finally:
        await w.stop()


async def test_render_only_counts_and_bind_exact_preview(launch):
    w, first, second = launch
    gate = w.verification(first)
    assert set(gate) == {"passed", "failed", "incomplete", "pending", "decision", "policy"}
    assert gate["passed"] == gate["failed"] == 1
    built_in = await w.preview_report(first)
    assert json.loads(built_in["text"]) == gate
    assert "token" not in built_in
    render = AsyncMock(return_value="نتيجة 1\nLine 2")
    publish = AsyncMock(return_value=None)
    w.reporter = RolePlugin("fixture", "reporter", "1", render)
    w.integration = RolePlugin("sink", "integration", "2", publish)
    preview = await w.preview_report(first)
    render.assert_awaited_once_with([gate])
    assert preview["gate"] == gate and gate["decision"] == "block"
    assert "private-ref" not in json.dumps(preview)
    assert preview["reporter"]["version"] == "1"
    assert preview["integration"]["plugin"] == "sink"
    retry = await w.preview_report(second)
    assert retry["request_id"] == preview["request_id"]
    assert retry["token"] != preview["token"]
    render.return_value = "new report"
    assert (await w.preview_report(first))["request_id"] != preview["request_id"]
    with pytest.raises(ValueError, match="Preview"):
        await w.publish_report(second, preview["token"])
    publish.assert_not_awaited()
    receipt = await w.publish_report(first, preview["token"])
    assert receipt == {"request_id": preview["request_id"]}
    publish.assert_awaited_once_with("نتيجة 1\nLine 2", preview["request_id"])
    with pytest.raises(ValueError, match="Preview"):
        await w.publish_report(first, preview["token"])
    saved = w.report_previews[retry["token"]]
    w.report_previews[retry["token"]] = (second, 0, *saved[2:])
    with pytest.raises(ValueError, match="Preview"):
        await w.publish_report(second, retry["token"])
    assert publish.await_count == 1


async def test_no_overlapping_publication_or_automatic_retry(launch):
    w, first, second = launch
    entered = asyncio.Event()
    release = asyncio.Event()

    async def deliver(text, key):
        entered.set()
        await release.wait()
        raise RuntimeError("private endpoint")

    w.integration = RolePlugin("sink", "integration", "2", deliver)
    preview = await w.preview_report(first)
    task = asyncio.create_task(w.publish_report(first, preview["token"]))
    await asyncio.wait_for(entered.wait(), 2)
    duplicate = await w.preview_report(second)
    try:
        with pytest.raises(ValueError, match="already being published"):
            await w.publish_report(second, duplicate["token"])
    finally:
        release.set()
    with pytest.raises(ValueError, match="Delivery unconfirmed") as err:
        await task
    assert "private endpoint" not in str(err.value)
    for p, id in [(preview, first), (duplicate, second)]:
        with pytest.raises(ValueError, match="Preview"):
            await w.publish_report(id, p["token"])
    assert not w.publishing
    assert (await w.preview_report(first))["request_id"] == preview["request_id"]


async def test_invalid_or_failed_reporter_never_authorizes_publication(launch):
    w, first, _ = launch
    w.integration = RolePlugin("sink", "integration", "2", AsyncMock())
    invalid = [
        "   ",
        None,
        "x" * 16001,
        "\ud800",
        "Failed: \u202e001\u202c",
        "\x1b[2Jok",
        "fail\rpass",
        RuntimeError("private text"),
    ]
    render = AsyncMock(side_effect=invalid)
    w.reporter = RolePlugin("fixture", "reporter", "1", render)
    for _ in invalid:
        with pytest.raises(ValueError, match="Reporter failed") as err:
            await w.preview_report(first)
        assert "private" not in str(err.value)
    assert not w.report_previews
    w.integration.invoke.assert_not_awaited()


async def test_destination_label_binds_report_without_disclosing_config(launch, monkeypatch):
    w, first, _ = launch
    publish = AsyncMock(return_value=None)
    w.integration = RolePlugin("sink", "integration", "2", publish)
    monkeypatch.setenv("STUDIO_REPORT_DESTINATION_LABEL", "Release review")
    original = await w.preview_report(first)
    assert original["destination"] == "Release review"
    monkeypatch.setenv("STUDIO_REPORT_DESTINATION_LABEL", "Quality review")
    with pytest.raises(ValueError, match="Preview"):
        await w.publish_report(first, original["token"])
    publish.assert_not_awaited()
    changed = await w.preview_report(first)
    assert changed["request_id"] != original["request_id"]
    w.integration = RolePlugin("other", "integration", "2", publish)
    with pytest.raises(ValueError, match="Preview"):
        await w.publish_report(first, changed["token"])
    publish.assert_not_awaited()
    monkeypatch.setenv(
        "STUDIO_REPORT_DESTINATION_LABEL", "https://private.example/secret?key=token"
    )
    unknown = await w.preview_report(first)
    assert not unknown.get("destination") and "private.example" not in json.dumps(unknown)
    monkeypatch.setenv("STUDIO_REPORT_DESTINATION_LABEL", "sk_test_0123456789")
    assert "destination" not in await w.preview_report(first)


async def test_baseline_choices_list_one_row_per_matching_launch(launch):
    w, first, second = launch
    w.launch("confirm", "", None, False, None)
    current = w.launch("booking", "another", "demo-fixed", False, None)
    await asyncio.gather(*w.jobs.values())
    choices = w.baselines(current[1])
    assert [row["id"] for row in choices] == [first]
    assert choices[0]["change"] == "private-ref"
    assert choices[0]["target"] == "demo"
    assert w.baselines(second)[0]["id"] == current[0]
    assert set(choices[0]) == {"id", "change", "target", "started"}


async def test_offline_trace_export_contains_only_redacted_lineage(launch):
    w, first, second = launch
    run = w.get(first)
    w.reporter = RolePlugin("fixture", "reporter", "1", AsyncMock())
    w.integration = RolePlugin("sink", "integration", "1", AsyncMock())
    trace = w.trace_report(first, 1)
    assert trace == w.trace_report(first, 1)
    assert trace["trace"] != w.trace_report(second, 1)["trace"]
    assert set(trace) == {"version", "scope", "trace", "events"}
    assert len(trace["events"]) == len(run["attempts"][0]["events"])
    assert all(set(event) == {"id", "parent", "turn", "kind"} for event in trace["events"])
    assert first not in json.dumps(trace) and "private-ref" not in json.dumps(trace)
    assert any(event["parent"] for event in trace["events"])
    w.reporter.invoke.assert_not_called()
    w.integration.invoke.assert_not_called()
