import pytest

from agent_studio.workspace import Workspace, init


async def test_manual_review_appends_a_grade_with_a_citation(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        p = w.project()
        s = p["definition"]["scenarios"][0]
        s["repeats"] = 2
        s["threshold"] = 0.5
        s["checks"] = s["checks"][:1] + [
            {"kind": "manual", "name": "Tone", "turn": 1, "expect": "Courteous?", "critical": True}
        ]
        w.save(p["revision"], None, p["definition"])
        (id,) = w.launch(s["id"], "", None, False, None)
        await w.jobs[id]
        before = w.get(id)
        assert before["verdict"] == "inconclusive"
        assert before["grades"][0]["attempts"][0]["checks"][1]["evidence"] == []
        w.pin(id)
        for check, citation in [("Tone", 3), ("Tone", 999), ("Tone", 0), ("Ask for a new day", 2)]:
            with pytest.raises(ValueError):
                w.manual_grade(id, 1, 1, check, "pass", "Recorded", citation, "cli")
        w.manual_grade(id, 1, 1, "Tone", "pass", "Polite", 2, "cli")
        assert w.get(id)["verdict"] == "inconclusive"
        with pytest.raises(ValueError, match="latest"):
            w.manual_grade(id, 1, 1, "Tone", "fail", "Stale", 2, "cli")
        w.manual_grade(id, 2, 2, "Tone", "fail", "Abrupt", 2, "mcp")
        assert w.get(id)["verdict"] == "fail"
        w.manual_grade(id, 3, 2, "Tone", "pass", "Corrected", 2, "web")
        after = w.get(id)
        assert after["verdict"] == "pass"
        assert after["attempts"] == before["attempts"]
        assert after["grades"][0] == before["grades"][0]
        assert after["grades"][2]["attempts"][1]["checks"][1]["manual_client"] == "mcp"
        assert after["grades"][-1]["revision"] == before["grades"][0]["revision"]
        assert w.compare(id)["baseline_version"] == 1
        assert w.verification(id)["incomplete"] == 1
        w.rejudge(id)
        await w.jobs[id]
        assert w.get(id)["verdict"] == "inconclusive"
    finally:
        await w.stop()
