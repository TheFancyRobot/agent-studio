import json
import time

import pytest
from fastapi.testclient import TestClient
from mcp import Client

from agent_studio import cli
from agent_studio.api import create_app
from agent_studio.workspace import Workspace, init

REF = "fix/#54?x=1 & y+%_"


@pytest.mark.asyncio
async def test_coverage_over_all_history(tmp_path):
    init(tmp_path)
    w = Workspace(tmp_path)
    try:
        assert w.changes() == {"total": 0, "tagged": 0, "distinct": 0, "actors": {}, "items": []}
        run = {
            "change": REF,
            "target": "alpha",
            "actor": "cli",
            "scenario": {"id": "test", "name": "One"},
            "execution": "completed",
            "busy": False,
            "verdict": "pass",
            "events": ["private evidence"],
        }
        for i, patch in enumerate(
            [
                {"change": "  " + REF + "  "},
                {"target": "beta", "actor": "mcp", "execution": "error", "verdict": "fail"},
                {"execution": "cancelled", "verdict": "inconclusive"},
                {"grading_error": "interrupted"},
                {"busy": True},
                {"verdict": "unjudged"},
                {"change": "  \t "},
                {"change": REF.upper()},
            ]
        ):
            w.store({**run, **patch, "id": str(i), "started": f"2026-01-0{i + 1}"})
        for i in range(101):
            w.store(dict(run, id=f"new{i}", change=f"new{i}", started="2026-02-01"))
        assert len(w.changes()["items"]) == 100
        assert w.changes(offset=100)["items"][-1]["change"] == REF
        # Counts and a filtered page should share one pass over the saved runs.
        scanned = []

        def reference(value):
            scanned.append(value)
            return (value or "").strip()

        w.db.create_function("change_ref", 1, reference)
        result = w.changes(search="#54?x=1 & y+%_")
        assert len(scanned) == result["total"]
        for empty in (w.changes(search="no such change"), w.changes(offset=200)):
            assert empty == {**result, "items": []}
        assert result == {
            "total": 109,
            "tagged": 108,
            "distinct": 103,
            "actors": {"mcp": 1, "cli": 108},
            "items": [
                {
                    "change": REF,
                    "runs": 6,
                    "targets": 2,
                    "scenarios": 1,
                    "latest": "2026-01-06",
                    "passed": 1,
                    "failed": 1,
                    "inconclusive": 1,
                    "errors": 1,
                    "cancelled": 1,
                    "actors": ["cli", "mcp"],
                    "judged": 3,
                }
            ],
        }
        for metric, expected in [
            ("pass", "0"),
            ("fail", "1"),
            ("error", "1"),
            ("inconclusive", "2"),
            ("cancelled", "2"),
        ]:
            assert [row["id"] for row in w.history(change=REF, metric=metric)] == [expected]
        assert w.history(change=REF, metric="fail", offset=1) == []
        assert [row["id"] for row in w.history(metric="pass", offset=100)] == [
            "new0",
            "7",
            "6",
            "0",
        ]
        assert [r["id"] for r in w.history(change="")] == ["6"]
        assert [r["id"] for r in w.history(4, REF)] == ["1", "0"]
        assert w.history(change=REF + "x") == []
        assert w.history(change=REF)[4]["actor"] == "mcp"
        assert "private evidence" not in str(w.history(change=REF))
    finally:
        await w.stop()


@pytest.mark.asyncio
async def test_change_filters_over_http_and_mcp(tmp_path, monkeypatch):
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:

        def get(method, path):
            assert method == "GET"
            return client.get("/api/" + path).raise_for_status().json()

        monkeypatch.setattr(cli, "call", get)
        for change in [REF, REF + "x", ""]:
            client.post(
                "/api/runs", json={"selection": "confirm", "change": change}
            ).raise_for_status()
        assert client.get("/api/runs?metric=unknown").status_code == 422
        assert cli.runs(metric="error", change=REF) == []
        assert len(cli.runs()) == 3
        assert len(cli.runs(change="")) == 1
        assert len(cli.changes(search=REF)["items"]) == 2
        async with Client(cli.mcp_server()) as agent:
            filtered = await agent.call_tool("runs", {"change": REF, "metric": "cancelled"})
            assert not filtered.is_error and not filtered.content
            response = await agent.call_tool("runs", {"change": REF})
            assert [json.loads(row.text)["change"] for row in response.content] == [REF]
            response = await agent.call_tool("changes", {"search": REF, "offset": 1})
            assert json.loads(response.content[0].text)["items"][0]["change"] == REF


@pytest.mark.asyncio
async def test_search_older_run_summaries(tmp_path):
    init(tmp_path)
    workspace = Workspace(tmp_path)
    try:
        for i in range(101):
            workspace.store(
                {
                    "id": f"{i:032x}",
                    "scenario": {"id": "demo", "name": "Example"},
                    "target": "local",
                    "change": "release_1% Straße",
                    "grading_error": None if i else "Rejudging interrupted.",
                    "events": ["private conversation"],
                    "triage": []
                    if i
                    else [
                        {"owner": "Previous", "disposition": "new"},
                        {"owner": "Équipe QA", "disposition": "resolved", "note": "sensitive"},
                    ],
                }
            )
    finally:
        await workspace.stop()
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:

        def search(term, offset=0):
            return (
                client.get("/api/runs", params={"search": term, "offset": offset})
                .raise_for_status()
                .json()
            )

        oldest = "0" * 32
        assert oldest not in [row["id"] for row in search("")]
        for term in ("équipe qa", "RESOLVED", oldest, "Grading interrupted"):
            assert [row["id"] for row in search(term)] == [oldest]
        assert search("release_1%", 100)[0]["id"] == oldest
        assert search("STRASSE", 100)[0]["id"] == oldest
        for term in ("previous", "sensitive", "private conversation", "release%"):
            assert search(term) == []


def test_optional_change_review_is_independent_of_automated_results(tmp_path):
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        ref = {"change": REF}
        review = "/api/change-review"
        assert client.get(review, params=ref).json()["entries"] == []
        ids = [
            client.post(
                "/api/runs",
                json={"selection": "reschedule", "target": "demo", "change": reference},
            ).json()["ids"][0]
            for reference in [REF, REF + "-other"]
        ]
        gate = f"/api/runs/{ids[0]}/verification"
        deadline = time.monotonic() + 10
        while (before := client.get(gate).json())["pending"]:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert before["failed"] == 1
        request = {
            **ref,
            "revision": 0,
            "decision": "pass",
            "reviewer": "Fixture reviewer",
            "note": "Private rationale.",
            "run_ids": [ids[0]],
        }
        assert client.post(review, json={**request, "run_ids": [ids[1]]}).status_code == 422
        assert client.post(review, json={**request, "revision": 10**100}).status_code == 422
        accepted = client.post(review, json=request).json()
        assert accepted["revision"] == 1 and accepted["entries"][0]["run_ids"] == [ids[0]]
        assert accepted["entries"][0]["reviewer"] == "Fixture reviewer"
        assert client.post(review, json=request).json() == accepted
        assert client.post(review, json={**request, "decision": "needs_work"}).status_code == 422
        item = client.get("/api/changes", params={"search": REF}).json()["items"][-1]
        assert item["review"] == "pass" and item["failed"] == 1
        assert request["note"] not in str(item) and ids[0] not in str(item)
        assert request["reviewer"] not in str(item)
        assert client.get(gate).json() == before
        assert (
            client.post(
                review,
                json={
                    **request,
                    "revision": 1,
                    "decision": "cleared",
                    "note": "",
                    "run_ids": [],
                },
            ).json()["revision"]
            == 2
        )
        assert (
            "review" not in client.get("/api/changes", params={"search": REF}).json()["items"][-1]
        )
        assert client.get(gate).json() == before


async def test_open_preview_workspace_with_an_earlier_change_review_schema(tmp_path):
    init(tmp_path)
    original = Workspace(tmp_path)
    try:
        original.db.executescript("""
            DROP TABLE change_reviews;
            CREATE TABLE change_reviews (
                reference TEXT NOT NULL, revision INTEGER NOT NULL, decision TEXT NOT NULL,
                note TEXT NOT NULL, run_id TEXT NOT NULL, client TEXT NOT NULL, at TEXT NOT NULL,
                PRIMARY KEY(reference, revision)
            );
        """)
        with original.db:
            original.db.executemany(
                "INSERT INTO change_reviews VALUES (?,?,?,?,?,?,?)",
                [
                    (REF, 1, "accepted", "old", "1" * 32, "web", "2026-01-01"),
                    (REF, 2, "changes_requested", "old again", "", "cli", "2026-01-02"),
                ],
            )
    finally:
        await original.stop()

    upgraded = Workspace(tmp_path)
    try:
        state = upgraded.change_review(REF)
        assert state["revision"] == 2
        assert [(r["decision"], r["run_ids"], r["reviewer"]) for r in state["entries"]] == [
            ("needs_work", [], ""),
            ("pass", ["1" * 32], ""),
        ]
        assert (
            upgraded.save_change_review(REF, 2, "inconclusive", "", [], "QA", "api")["revision"]
            == 3
        )
    finally:
        await upgraded.stop()


async def test_review_inbox_filters_current_triage_before_pagination(tmp_path):
    init(tmp_path)
    w = Workspace(tmp_path)
    try:
        for n in range(105):
            triage = (
                [{"owner": "Booking QA", "disposition": "confirmed", "note": "private detail"}]
                if n < 2
                else []
            )
            if n == 1:
                triage.append({"owner": "Booking QA", "disposition": "resolved"})
            w.store(
                {
                    "id": f"{n:032x}",
                    "scenario": {"id": "demo", "name": "Example"},
                    "target": "local",
                    "change": "release",
                    "triage": triage,
                }
            )
        [item] = w.history(inbox=True, search="booking qa")
        assert item["id"] == "0" * 32 and item["disposition"] == "confirmed"
        assert w.history(inbox=True, search="private detail") == []
        assert w.history(inbox=True, offset=100) == []
        assert item["id"] not in {row["id"] for row in w.history()}
    finally:
        await w.stop()
