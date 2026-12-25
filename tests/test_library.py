import asyncio
from copy import deepcopy

import pytest
import yaml

from agent_studio.schema import parse
from agent_studio.workspace import Workspace, init


def shared_project():
    return {
        "version": 1,
        "project": "Shared criteria",
        "fixtures": {"question": ["When is my next appointment?"]},
        "rubrics": {"time": [{"name": "Day", "kind": "contains", "expect": "Thursday"}]},
        "scenarios": [
            {"id": name, "name": name, "target": "demo", "turns": "question", "checks": "time"}
            for name in ["first", "second"]
        ],
        "suites": {"both": ["first", "second"]},
    }


@pytest.mark.parametrize(
    "invalid",
    [
        {"turns": "missing"},
        {"checks": "missing"},
        {"turns": "../secret"},
        {"checks": "https://example.com"},
        {"interrupt": {"turn": 2, "after_ms": 20}},
    ],
)
def test_validate_links_before_save(invalid):
    d = shared_project()
    d["scenarios"][1].update(invalid)
    with pytest.raises(ValueError):
        parse(yaml.safe_dump(d))


def test_validate_unused_library_entries():
    d = shared_project()
    for field, value in [
        ("fixtures", [" "]),
        ("fixtures", ["x"] * 51),
        ("rubrics", []),
        ("rubrics", d["rubrics"]["time"] * 2),
        ("rubrics", [{"kind": "manual", "name": "Review"}]),
    ]:
        bad = deepcopy(d)
        bad[field]["unused"] = value
        with pytest.raises(ValueError):
            parse(yaml.safe_dump(bad))


async def test_shared_inputs_and_regrading_preserve_snapshots(tmp_path):
    init(tmp_path)
    w = Workspace(tmp_path)
    try:
        d = shared_project()
        rev = w.project()["revision"]
        preview = w.preview(rev, None, d)
        assert w.project()["revision"] == rev
        p = w.save(rev, preview["source"], None)
        assert p["definition"]["scenarios"][0]["turns"] == "question"
        assert p["definition"]["scenarios"][1]["checks"] == "time"
        ids = w.launch("both", "", None, False, None)
        await asyncio.gather(*w.jobs.values())
        original = [w.get(id) for id in ids]
        gate = w.verification(ids[0])
        old = w.launch_grades(ids[0])
        d["rubrics"]["time"][0]["expect"] = "Tuesday"
        d["fixtures"]["question"][0] = "A different caller."
        w.save(p["revision"], None, d)
        with pytest.raises(ValueError, match="expired"):
            w.launch_grades(ids[0], old["revision"])
        w.launch_grades(ids[0], w.launch_grades(ids[0])["revision"])
        await asyncio.gather(*w.jobs.values())
        for id, before in zip(ids, original):
            after = w.get(id)
            assert before["verdict"] == "pass" and after["verdict"] == "fail"
            assert after["grades"][0] == before["grades"][0]
            assert after["attempts"] == before["attempts"]
            assert after["scenario"]["turns"] == ["When is my next appointment?"]
            assert after["scenario"]["checks"][0]["expect"] == "Thursday"
        assert w.verification(ids[0]) == gate
        w.rejudge(ids[0])
        await w.jobs[ids[0]]
        assert w.get(ids[0])["verdict"] == "fail"
        (fresh,) = w.launch("second", "", None, False, None)
        await w.jobs[fresh]
        assert w.get(fresh)["scenario"]["turns"] == ["A different caller."]
    finally:
        await w.stop()


async def test_shared_caller_profile_has_a_revision_and_preserves_previous_runs(tmp_path):
    class Caller:
        def __init__(self):
            self.prompts = []

        def identity(self):
            return {"model": "local-fixture", "version": "1"}

        async def complete(self, messages):
            self.prompts.append(messages[1]["content"])
            return "I meant Thursday."

    init(tmp_path)
    w = Workspace(tmp_path)
    try:
        caller = Caller()
        w.caller = caller
        definition = shared_project()
        definition["caller_profiles"] = {
            "booking": {"behavior": "correction", "goal": "Correct the booked day.", "max_turns": 2}
        }
        definition["scenarios"].append({**definition["scenarios"][1], "id": "third"})
        definition["suites"]["both"].append("third")
        for scenario in definition["scenarios"]:
            scenario["caller_profile"] = "booking"
        saved = w.save(w.project()["revision"], None, definition)
        previous = saved["resolved_callers"]["first"]
        assert saved["resolved_callers"]["second"] == previous
        assert saved["resolved_callers"]["third"] == previous
        ids = w.launch("both", "", None, False, None)
        await asyncio.gather(*w.jobs.values())
        before = w.get(ids[0])
        assert before["scenario"]["caller_profile_revision"] == previous["caller_profile_revision"]
        assert "Correct the booked day." in before["scenario"]["persona"]
        assert before["scenario"]["max_turns"] == 2
        assert len(caller.prompts) == 3
        assert all("correct it once" in prompt for prompt in caller.prompts)

        definition["caller_profiles"]["booking"].update(
            goal="Ask for one handoff.", behavior="handoff"
        )
        preview = w.preview(saved["revision"], None, definition)
        assert "Changed caller profiles · booking" in preview["summary"]
        for scenario in ("first", "second", "third"):
            assert f"{scenario} · New revision of caller profile booking" in preview["summary"]
        after = w.save(saved["revision"], preview["source"], None)
        current = after["resolved_callers"]["first"]
        assert current["caller_profile_revision"] != previous["caller_profile_revision"]
        assert w.get(ids[0])["scenario"] == before["scenario"]
        fresh = w.launch("first", "", None, False, None)[0]
        await w.jobs[fresh]
        assert (
            w.get(fresh)["scenario"]["caller_profile_revision"]
            == current["caller_profile_revision"]
        )
        assert "Ask for one handoff." in caller.prompts[-1]

        definition["scenarios"][0]["persona"] = "Conflicting inline instructions"
        with pytest.raises(ValueError, match="Choose a caller profile or inline persona"):
            parse(yaml.safe_dump(definition))
    finally:
        await w.stop()


@pytest.mark.parametrize(
    ("generated", "delivered"),
    [
        ("[END]", []),
        ("My ticket number is six one eight. [END]", ["My ticket number is six one eight."]),
        ("When is my appointment?\n[END]", ["When is my appointment?"]),
        ("Is [END] a marker?", ["Is [END] a marker?"]),
    ],
)
async def test_only_a_final_caller_marker_ends_the_conversation(tmp_path, generated, delivered):
    from unittest.mock import AsyncMock, Mock

    definition = shared_project()
    opening = "When does this end? [END]"
    definition["scenarios"][0].update(turns=[opening], persona="Check my ticket.", max_turns=4)
    init(tmp_path)
    w = Workspace(tmp_path)
    try:
        w.caller = Mock()
        w.caller.identity.return_value = {"model": "fixture"}
        w.caller.complete = AsyncMock(side_effect=[generated, "[END]"])
        w.save(w.project()["revision"], None, definition)
        (rid,) = w.launch("first", "", None, False, None)
        await w.jobs[rid]
        run = w.get(rid)
        assert run["execution"] == "completed"
        events = run["attempts"][0]["events"]
        assert [e["text"] for e in events if e["kind"] == "caller"] == [opening, *delivered]
        assert events[-1]["kind"] == "agent" and events[-1]["turn"] == 1 + len(delivered)
        assert w.caller.complete.await_count == (1 if generated.endswith("[END]") else 2)
    finally:
        await w.stop()
