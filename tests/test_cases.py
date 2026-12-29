import asyncio
import json
import sys
import time
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_studio.api import create_app
from agent_studio.cases import DatasetCommit, DatasetImport, PlanSelection, PlanStart, parse_cases
from agent_studio.sdk import Adapter, Event
from agent_studio.storage import encrypt
from agent_studio.voice_worker import VoiceProcess
from agent_studio.workspace import Workspace, init


def records(count=50, day="Friday"):
    return [
        {
            "id": f"booking-{number:02}",
            "inputs": {"day": day},
            "expected": {"day": day},
            "tags": ["booking"],
        }
        for number in range(count)
    ]


def source(rows):
    return "\n".join(map(json.dumps, rows))


def install_template(w):
    project = w.project()
    project["definition"]["scenarios"][0].update(
        turns=["I need to move my appointment.", "{{input.day}} morning, please."],
        checks=[
            {
                "name": "Requested day",
                "kind": "argument",
                "tool": "reschedule",
                "field": "day",
                "expect": "{{expect.day}}",
            },
        ],
    )
    w.save(project["revision"], None, project["definition"])


def commit(w, rows, previous=""):
    body = DatasetImport(format="jsonl", source=source(rows), previous=previous)
    draft = w.datasets.preview("bookings", body)
    assert not draft["errors"]
    result = w.datasets.commit(
        "bookings", DatasetCommit(revision=draft["revision"], **body.model_dump())
    )
    return result["revision"]


def test_preview_is_read_only_includes_line_errors_and_commits_only_reviewed_rows(tmp_path):
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        api = "/api/datasets/bookings"
        body = {"format": "jsonl", "source": source(records())}
        bad = client.post(
            api + "/preview", json={**body, "source": body["source"] + "\nprivate-value"}
        )
        assert bad.json()["errors"][0]["line"] == 51
        assert bad.json()["revision"] is None
        assert "private-value" not in bad.text
        draft = client.post(api + "/preview", json=body).json()
        assert len(draft["cases"]) == len(draft["added"]) == 50
        assert client.get("/api/datasets").json() == []
        forged = client.put(
            api,
            json={**body, "source": source(records(50, "Monday")), "revision": draft["revision"]},
        )
        assert forged.status_code == 422
        assert client.get("/api/datasets").json() == []
        for _ in range(2):
            saved = client.put(api, json={**body, "revision": draft["revision"]})
            assert saved.status_code == 200
            assert saved.json()["revisions"] == [draft["revision"]]
        assert client.get(api).json()["cases"] == records()


def test_case_formats_reject_unknown_fields_duplicate_ids_and_malformed_rows():
    rows, errors = parse_cases(
        'id,input.day,expect.day,tags\ncase-1,Friday,"Friday",voice booking\ncase-1,Monday,Monday,booking\ncase-2,Monday',
        "csv",
    )
    assert rows == [
        {
            "id": "case-1",
            "inputs": {"day": "Friday"},
            "expected": {"day": "Friday"},
            "tags": ["booking", "voice"],
        }
    ]
    assert [row["line"] for row in errors] == [3, 4]
    for data, fmt in [
        ('{"id":"case-1","id":"case-2"}', "jsonl"),
        ('{"id":"case-1","target":"vapi.live"}', "jsonl"),
        ('id,input.day\na,"unterminated', "csv"),
        ("id,input.day,input.day\na,x,x", "csv"),
        ("id,api_key\na,hidden", "csv"),
    ]:
        assert parse_cases(data, fmt)[1]


async def test_case_plan_rejects_a_decision_prefix_it_cannot_preview(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        install_template(w)
        project = w.project()
        scenario = project["definition"]["scenarios"][0]
        scenario["turns"] = ["{{input.day}} morning, please."]
        scenario["mocks"] = {"reschedule": {"saved": True, "day": "Friday"}}
        scenario["decision_prefix"] = [
            {"role": "caller", "text": "Friday please."},
            {"role": "agent", "text": "Should I confirm Friday?"},
        ]
        w.save(project["revision"], None, project["definition"])
        revision = commit(w, records(1))
        selection = PlanSelection(
            selection="reschedule",
            dataset="bookings",
            dataset_revision=revision,
            targets=["demo-fixed"],
        )
        with pytest.raises(ValueError, match="decision prefixes"):
            w.plan_preview(selection)
        assert not w.jobs and not w.history()
    finally:
        await w.stop()


async def test_case_launch_snapshots_safe_substitution_and_original_comparison(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        install_template(w)
        revision = commit(w, records(1))
        selection = PlanSelection(
            selection="reschedule",
            dataset="bookings",
            dataset_revision=revision,
            targets=["demo-fixed", "demo"],
        )
        preview = w.plan_preview(selection)
        assert preview["planned"] == 2
        assert not w.jobs and not w.history()
        request = PlanStart(selection=selection, preview=preview["preview"], key="first")
        receipt = w.start_plan(request, "api")
        assert receipt == w.start_plan(request, "api")
        assert [g["target"] for g in receipt["launches"]] == ["demo-fixed", "demo"]
        await asyncio.gather(*w.jobs.values())
        before, after = (group["ids"][0] for group in receipt["launches"])
        old = w.get(after)
        assert old["case"]["revision"] == revision
        assert old["scenario"]["turns"][-1] == "Friday morning, please."
        report = w.regression_report(after, before)
        assert report["rows"][0]["status"] == "regressed"
        assert report["rows"][0]["after"]["case"]["id"] == "booking-00"
        assert "inputs" not in json.dumps(report)
        unchanged = commit(w, reversed(records(1)), revision)
        assert unchanged == revision
        alternate = commit(w, records(1, "Monday"), revision)
        assert alternate != revision
        assert w.datasets.get("bookings", revision)["cases"] == records(1)
        assert w.get(after)["scenario"] == old["scenario"]
        assert w.get(after)["case"] == old["case"]
        w.rejudge(after)
        await asyncio.gather(*w.jobs.values())
        assert w.regression_report(after, before) == report
        with pytest.raises(ValueError, match="dataset changed"):
            commit(w, records(1, "Tuesday"), revision)
    finally:
        await w.stop()

    w = Workspace(tmp_path)
    try:
        assert w.plan_status("first")["runs"] == receipt_status(before, after)
        assert w.start_plan(request, "api")["launches"] == receipt["launches"]
        assert not w.jobs
    finally:
        await w.stop()


def receipt_status(before, after):
    return [
        {"id": before, "execution": "completed", "busy": False, "outcome": "passed"},
        {"id": after, "execution": "completed", "busy": False, "outcome": "failed"},
    ]


async def test_matrix_preview_pins_setup_and_cancels_remaining_without_losing_results(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        install_template(w)
        rev = commit(w, records(12))
        body = PlanSelection(
            selection="reschedule",
            dataset="bookings",
            dataset_revision=rev,
            targets=["demo-fixed", "demo"],
            attempts=2,
            change="partial-release",
        )
        draft = w.plan_preview(body)
        assert draft["planned"] == 48
        assert len(draft["cases"]) == 12
        project = w.path.read_text()
        w.path.write_text(project + "\n# Edited after preview\n")
        with pytest.raises(ValueError, match="preview changed"):
            w.start_plan(PlanStart(selection=body, preview=draft["preview"], key="two"), "web")
        assert not w.history()
        draft = w.plan_preview(body)
        request = PlanStart(selection=body, preview=draft["preview"], key="two")
        started = w.start_plan(request, "web")
        first = started["launches"][0]["ids"][0]
        await w.jobs[first]
        w.cancel_plan("two")
        await asyncio.gather(*w.jobs.values(), return_exceptions=True)
        statuses = w.plan_status("two")["runs"]
        assert statuses[0]["id"] == first
        assert statuses[0]["outcome"] == "passed"
        cancelled = sum(run["execution"] == "cancelled" for run in statuses)
        assert cancelled >= 22
        cohorts = w.release_trends()["cohorts"]
        assert len(cohorts) == 24
        releases = [group["releases"][0] for group in cohorts]
        assert sum(row["cancelled"] for row in releases) == cancelled
        assert sum(row["missing"] for row in releases) == 2 * cancelled
        assert sum(row["planned"] for row in releases) == draft["planned"]
        assert all(not group["graded"] for group in cohorts if group["releases"][0]["cancelled"])
        assert w.start_plan(request, "web")["runs"] == statuses
        with pytest.raises(ValueError, match="different parameters"):
            w.start_plan(request.model_copy(update={"preview": "0" * 64}), "web")
    finally:
        await w.stop()


@pytest.mark.parametrize("end_status", [204, 202])
async def test_provider_plan_requires_consent_and_stops_on_uncertain_cleanup(
    tmp_path, monkeypatch, end_status
):
    monkeypatch.setenv("STUDIO_RETELL_KEY", "private-key")
    monkeypatch.setenv("STUDIO_RETELL_AGENT_ID", "desk")
    turns = []

    async def respond(self, request):
        if request.url.path == "/create-chat":
            return httpx.Response(201, json={"chat_id": "private-chat"})
        if request.url.path == "/create-chat-completion":
            turns.append(json.loads(request.content)["content"])
            return httpx.Response(200, json={"messages": [{"role": "agent", "content": "Friday"}]})
        assert request.method == "PATCH" and request.url.path == "/end-chat/private-chat"
        return httpx.Response(end_status)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        project = w.project()
        project["definition"]["scenarios"][0].update(
            turns=["How about {{input.day}}?"],
            checks=[{"name": "Day", "kind": "contains", "expect": "{{expect.day}}"}],
        )
        w.save(project["revision"], None, project["definition"])
        cases = records(2)
        cases[0]["expected"]["day"] = "Thursday"
        selection = PlanSelection(
            selection="reschedule",
            dataset="bookings",
            dataset_revision=commit(w, cases),
            targets=["retell", "demo-fixed"],
            attempts=2,
        )
        with pytest.raises(ValueError, match="one target"):
            w.plan_preview(selection, worker_revision=w.project()["revision"])
        draft = w.plan_preview(selection)
        assert draft["planned"] == 8 and draft["external_attempts"] == 4
        assert draft["cases"][0]["turns"] == ["How about Friday?"]
        assert draft["targets"][0]["tools"] == "external"
        assert draft["targets"][0]["mode"] == "text"
        assert "private-" not in json.dumps(draft)
        request = PlanStart(selection=selection, key="qa", preview=draft["preview"])
        with pytest.raises(ValueError, match="Confirm"):
            w.start_plan(request, "mcp")
        request = request.model_copy(update={"confirm_external": True})
        w.account_edits += 1
        with pytest.raises(ValueError, match="preview changed"):
            w.start_plan(request, "mcp")
        assert not turns and not w.jobs and not w.history()
        request = request.model_copy(update={"preview": w.plan_preview(selection)["preview"]})
        receipt = w.start_plan(request, "mcp")
        assert w.start_plan(request, "mcp") == receipt
        await asyncio.gather(*w.jobs.values(), return_exceptions=True)
        result = w.plan_status("qa")
        assert result == w.start_plan(request, "mcp")
        assert "private-" not in json.dumps(result)
        rows = result["runs"]
        assert all(not row["busy"] for row in rows)
        first = w.get(rows[0]["id"])
        assert "private-" not in json.dumps(first)
        if end_status == 204:
            assert turns == ["How about Friday?"] * 4
            assert [row["execution"] for row in rows] == ["completed"] * 4
            assert [row["outcome"] for row in rows[:2]] == ["failed", "passed"]
        else:
            assert turns == ["How about Friday?"]
            assert [row["execution"] for row in rows] == ["error"] + ["cancelled"] * 3
            assert first["attempts"][0]["chat_end_unconfirmed"]
    finally:
        await w.stop()


@pytest.mark.parametrize("already_exited", [False, True])
async def test_voice_worker_failure_after_reply_stops_provider_plan(tmp_path, already_exited):
    starts = []

    class Worker(VoiceProcess):
        async def start(self):
            starts.append(True)
            self.process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-c",
                "import sys; " + ("" if already_exited else "sys.stdin.read(); ") + "sys.exit(1)",
                stdin=asyncio.subprocess.PIPE,
            )
            if already_exited:
                await self.process.wait()

        async def turn(self, text):
            yield Event(kind="agent", text="Thursday at 10 AM.")

    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        w.registry["test-voice"] = Adapter(lambda: Worker(""), "fixture", mode="audio")
        selection = PlanSelection(
            selection="confirm",
            dataset="bookings",
            dataset_revision=commit(w, records(2)),
            targets=["test-voice"],
            attempts=2,
        )
        draft = w.plan_preview(selection)
        request = PlanStart(
            selection=selection, key="worker", preview=draft["preview"], confirm_external=True
        )
        w.start_plan(request, "api")
        await asyncio.gather(*w.jobs.values(), return_exceptions=True)
        first, second = w.plan_status("worker")["runs"]
        assert len(starts) == 1
        assert first["execution"] == "error" and second["execution"] == "cancelled"
        assert "Voice worker" in w.get(first["id"])["error"]
    finally:
        await w.stop()


async def test_plans_reject_unpinned_external_targets_and_active_sip(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        w.registry["livekit-sip"] = replace(w.registry["demo"], mode="telephony")
        plan = PlanSelection(selection="reschedule", targets=["demo"])
        with pytest.raises(ValueError, match="dataset"):
            w.plan_preview(plan.model_copy(update={"targets": ["chat"]}))
        revision = commit(w, records(1))
        for target in ("livekit-sip", "unconfigured"):
            with pytest.raises(ValueError, match="SIP|not configured"):
                w.plan_preview(
                    plan.model_copy(
                        update={
                            "dataset": "bookings",
                            "dataset_revision": revision,
                            "targets": [target],
                        }
                    )
                )
        with pytest.raises(ValueError):
            PlanSelection(selection="reschedule", targets=["https://example.com"])
        assert not w.history()
    finally:
        await w.stop()


async def test_encrypt_preserves_case_history_and_plan_receipt(tmp_path):
    root = tmp_path / "workspace"
    init(root, examples=True, plaintext=True)
    w = Workspace(root)
    try:
        install_template(w)
        first = commit(w, records(1))
        second = commit(w, records(1, "Monday"), first)
        selection = PlanSelection(
            selection="reschedule", dataset="bookings", dataset_revision=first, targets=["demo"]
        )
        preview = w.plan_preview(selection)
        request = PlanStart(selection=selection, preview=preview["preview"], key="booking")
        w.start_plan(request, "api")
        await asyncio.gather(*w.jobs.values())
        receipt = w.plan_status("booking")
    finally:
        await w.stop()

    encrypt(root, tmp_path / "plaintext-backup")

    w = Workspace(root)
    try:
        assert w.encrypted
        assert w.datasets.get("bookings")["revisions"] == [second, first]
        assert w.datasets.get("bookings", first)["cases"] == records(1)
        assert w.start_plan(request, "api") == receipt
        assert not w.jobs
    finally:
        await w.stop()


def test_curate_five_failures_saves_only_reviewed_fictional_cases(tmp_path):
    init(tmp_path, examples=True)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        launches = [
            client.post("/api/runs", json={"selection": "reschedule", "target": "demo"}).json()[
                "ids"
            ][0]
            for _ in range(5)
        ]
        deadline = time.monotonic() + 10
        while True:
            evidence = [client.get(f"/api/runs/{id}").json() for id in launches]
            if all(not run["busy"] for run in evidence):
                break
            assert time.monotonic() < deadline
            time.sleep(0.02)
        rows = []
        for i, run in enumerate(evidence):
            grade = run["grades"][0]["attempts"][0]
            failed = next(check["name"] for check in grade["checks"] if check["outcome"] == "fail")
            rows.append(
                {
                    "case": {
                        "id": f"example-{i}",
                        "inputs": {"request": f"Fictional booking {min(i, 3)}."},
                        "expected": {"reply": "Friday"},
                    },
                    "source": {"run": run["id"], "grade": 1, "attempt": 1, "checks": [failed]},
                }
            )
        rows[0]["case"]["inputs"]["request"] += " private-token"
        path = "/api/datasets/failures"
        body = {"rows": rows}
        review = client.post(path + "/curation/preview", json=body).json()
        assert review["preview"] is None
        assert review["errors"] == [
            {"line": 5, "message": "This intent and expectation already exist."}
        ]
        assert client.get("/api/datasets").json() == []

        rows.pop()
        rows[0]["case"]["inputs"]["request"] = "Fictional booking 0."
        review = client.post(path + "/curation/preview", json=body).json()
        assert review["errors"] == []
        assert "private-token" not in json.dumps(review)
        assert all(id not in json.dumps(review) for id in launches)
        bad = {**body, "preview": review["preview"], "rows": rows[:3]}
        assert client.post(path + "/curation", json=bad).status_code == 422
        saved = client.post(path + "/curation", json={**body, "preview": review["preview"]})
        assert saved.status_code == 200
        revision = saved.json()["revision"]
        assert saved.json()["cases"] == review["cases"]
        assert all(id not in saved.text for id in launches)
        assert len(client.get("/api/runs").json()) == 5
        sources = client.get(path + "/sources", params={"revision": revision}).json()
        assert sources["example-0"] == rows[0]["source"]
        assert len(sources) == 4

        updated = saved.json()["cases"]
        updated[1]["inputs"]["request"] = "Reused ID with a different purpose."
        updated.pop(2)
        replacement = {"format": "jsonl", "source": source(updated), "previous": revision}
        new = client.post(path + "/preview", json=replacement).json()["revision"]
        assert client.put(path, json={**replacement, "revision": new}).status_code == 200
        inherited = client.get(path + "/sources", params={"revision": new}).json()
        assert set(inherited) == {"example-0", "example-3"}
        retry = client.post(path + "/curation", json={**body, "preview": review["preview"]})
        assert retry.json()["revision"] == revision
        assert client.get(path).json()["revisions"] == [new, revision]
        assert "private-token" not in (tmp_path / "studio.yaml").read_text()


def test_imported_event_citation_requires_saved_trace_and_stays_private(tmp_path):
    root = tmp_path / "studio"
    init(root, plaintext=True)
    trace = {
        "version": 1,
        "scope": "workspace",
        "trace": "a" * 32,
        "events": [
            {"id": 2, "turn": 1, "kind": "caller"},
            {"id": 4, "turn": 1, "parent": 2, "kind": "agent"},
        ],
    }
    path = "/api/datasets/booking"
    with TestClient(create_app(root), base_url="http://127.0.0.1") as client:
        draft = client.post("/api/trace-files/preview", json=trace).json()
        citation = {
            "trace": trace["trace"],
            "revision": draft["revision"],
            "event": trace["events"][1],
        }

        def rows(**changes):
            return {"rows": [{"case": records(1)[0], "source": {**citation, **changes}}]}

        preview = path + "/curation/preview"
        assert client.post(preview, json=rows()).json()["preview"] is None
        assert client.put(
            "/api/trace-files", params={"revision": draft["revision"]}, json=trace
        ).is_success
        assert client.post(preview, json=rows(revision="b" * 64)).json()["errors"]
        assert client.post(preview, json=rows(event={**citation["event"], "kind": "tool"})).json()[
            "errors"
        ]
        assert (
            client.post(
                preview, json=rows(event={**citation["event"], "text": "private"})
            ).status_code
            == 422
        )
        review = client.post(preview, json=rows()).json()
        assert review["preview"] and review["cases"] == records(1)
        wrong = {**rows(event=trace["events"][0]), "preview": review["preview"]}
        assert client.post(path + "/curation", json=wrong).status_code == 422
        assert client.get("/api/datasets").json() == []
        body = {**rows(), "preview": review["preview"]}
        saved = client.post(path + "/curation", json=body)
        assert saved.is_success and trace["trace"] not in saved.text
        revision = saved.json()["revision"]
        assert client.get(path + "/sources", params={"revision": revision}).json() == {}
        assert client.get("/api/runs").json() == []

    encrypt(root, tmp_path / "backup")
    with TestClient(create_app(root), base_url="http://127.0.0.1") as client:

        def links(rev):
            return client.get(path + "/sources", params={"revision": rev, "traces": True}).json()

        def replace(previous, cases):
            data = {"previous": previous, "format": "jsonl", "source": source(cases)}
            new = client.post(path + "/preview", json=data).json()["revision"]
            assert client.put(path, json={**data, "revision": new}).is_success
            return new

        extended = replace(revision, records(2))
        changed = replace(extended, records(2, "Monday"))
        assert links(revision) == links(extended) == {"booking-00": citation}
        assert links(changed) == {}
        assert client.post(path + "/curation", json=body).json()["revision"] == revision
        assert client.get(path).json()["revisions"] == [changed, extended, revision]
        assert client.get("/api/runs").json() == []


async def test_release_trends_keep_original_counts_and_separate_definition_changes(tmp_path):
    init(tmp_path, examples=True)
    w = Workspace(tmp_path)
    try:
        install_template(w)
        revision = commit(w, records(1))
        history = {}
        for n in range(1, 6):
            if n == 4:
                current = w.project()
                current["definition"]["scenarios"][0]["checks"][0]["name"] = "New criterion"
                w.save(current["revision"], None, current["definition"])
            if n == 5:
                revision = commit(w, records(1, "Monday"), revision)
            ref = f"release-{n}"
            requested = PlanSelection(
                selection="reschedule",
                dataset="bookings",
                dataset_revision=revision,
                targets=["demo-fixed", "demo"],
                change=ref,
                attempts=3 if n == 2 else 2,
            )
            preview = w.plan_preview(requested)
            receipt = w.start_plan(
                PlanStart(selection=requested, preview=preview["preview"], key=ref), "api"
            )
            await asyncio.gather(*w.jobs.values())
            id = receipt["launches"][0]["ids"][0]
            run = w.get(id)
            history[ref] = id
            if n == 3:
                run["grades"][0]["attempts"][0]["verdict"] = "fail"
                timings = iter((0, 31, 6, None))
                for attempt in run["attempts"]:
                    for event in attempt["events"]:
                        if event["kind"] == "agent":
                            event["latency_ms"] = next(timings)
                        else:
                            event["latency_ms"] = 5000
                w.store(run)
        report = w.release_trends()
        assert not report["truncated"]
        assert len(report["cohorts"]) == 6
        fixed = [group for group in report["cohorts"] if group["target"] == "demo-fixed"]
        assert [len(group["releases"]) for group in fixed] == [1, 1, 3]
        assert fixed[0]["revision"] != fixed[1]["revision"]
        assert fixed[1]["criterion"] != fixed[2]["criterion"]
        third, second, first = fixed[-1]["releases"]
        assert third["unstable"] and (third["passed"], third["failed"]) == (1, 1)
        assert third["reply_ms"] == {"count": 3, "replies": 4, "p50": 6, "p95": 31}
        assert second["reply_ms"]["count"] == second["reply_ms"]["replies"] == 6
        assert second["planned"] == 3 and second["passed"] == 3
        assert first["planned"] == 2 and first["passed"] == 2
        assert all(
            entry["runs"] == [{"id": history[entry["change"]], "has_attempts": True}]
            for entry in fixed[-1]["releases"]
        )
        assert "inputs" not in json.dumps(report) and "Friday" not in json.dumps(report)
        w.rejudge(history["release-3"])
        await asyncio.gather(*w.jobs.values())
        assert w.release_trends() == report
        empty = w.get(history["release-1"])
        empty["id"] = "a" * 32
        empty["change"] = "cancelled-before-attempt"
        empty["attempts"] = []
        empty["grades"][0]["attempts"] = []
        w.store(empty)
        cancelled = w.release_trends()["cohorts"][0]["releases"][0]
        assert cancelled["planned"] == 2 and cancelled["passed"] == cancelled["failed"] == 0
        assert cancelled["runs"] == [{"id": empty["id"], "has_attempts": False}]
        assert cancelled["reply_ms"] == {"count": 0, "replies": 0, "p50": None, "p95": None}
        assert cancelled["missing"] == 2 and not cancelled["unjudged"]

        interrupted = w.get(history["release-1"])
        interrupted.update(id="b" * 32, execution="error", original_graded=False, grades=[])
        interrupted["attempts"].pop()
        w.store(interrupted)
        gap = w.release_trends()["cohorts"][0]
        assert not gap["graded"] and gap["id"] != fixed[-1]["id"]
        item = gap["releases"][0]
        assert item["errors"] == item["missing"] == item["unjudged"] == 1
        assert not item["passed"] and not item["failed"]
        w.rejudge(interrupted["id"])
        await asyncio.gather(*w.jobs.values())
        assert w.get(interrupted["id"])["grades"][0]["attempts"][0]["verdict"] == "pass"
        assert w.release_trends()["cohorts"][0] == gap

    finally:
        await w.stop()
