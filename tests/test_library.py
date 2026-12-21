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
