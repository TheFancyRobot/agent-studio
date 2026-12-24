"""A release gate evaluates the original launch, independent of later rejudging."""

import json
import re
from collections import Counter
from math import ceil
from typing import Literal

from pydantic import Field

from .schema import Name, Schema, digest

Incomplete = Literal["block", "warn"]


class GatePolicy(Schema):
    incomplete: Incomplete = "block"
    suites: dict[Name, Incomplete] = Field(default_factory=dict)


class GitHubApproval(Schema):
    repository_id: str = Field(pattern=r"^[1-9][0-9]*$")
    commit: str = Field(pattern=r"^[0-9a-f]{40}([0-9a-f]{24})?$")
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    suite: Name
    target: Name
    incomplete: Incomplete = "block"
    report: Literal["status", "counts"] = "status"


class GateResult(Schema):
    decision: Literal["pass", "warn", "block", "pending"]
    policy: Incomplete
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    incomplete: int = Field(ge=0)
    pending: int = Field(ge=0)


def outcome(run):
    if run["verdict"] == "fail":
        return "failed"
    if (
        run["execution"] == "completed"
        and run["verdict"] == "pass"
        and not run.get("grading_error")
    ):
        return "passed"
    return "incomplete"


def decision(failed, pending, incomplete, policy):
    if failed:
        return "block"
    if pending:
        return "pending"
    return policy if incomplete else "pass"


def report(results, policy):
    counts = Counter(results)
    if not counts or set(counts) - {"failed", "passed", "incomplete", None}:
        raise ValueError("Invalid launch evidence.")
    return {
        "decision": decision(counts["failed"], counts[None], counts["incomplete"], policy),
        "policy": policy,
        "passed": counts["passed"],
        "failed": counts["failed"],
        "incomplete": counts["incomplete"],
        "pending": counts[None],
    }


def launch_results(launch, get):
    entries = {}
    for id in launch["ids"]:
        run = get(id)
        scenario = run["scenario"]["id"]
        if run.get("launch") != launch or scenario in entries:
            raise ValueError("Inconsistent launch membership.")
        result = run.get("original_outcome", "pending")
        # Older incomplete launches can have a later rejudge as their first grade.
        graded = run.get("original_graded", result in {"passed", "failed"})
        grade = run["grades"][0] if graded and run["grades"] else None
        policy = grade["policy"] if grade else None
        if policy and not any(c["kind"] == "judge" for c in policy["checks"]):
            policy = {k: v for k, v in policy.items() if k not in {"judge", "prompt"}}
        setup = digest(
            [
                {k: v for k, v in run["scenario"].items() if k not in {"name", "target", "mocks"}},
                # Result checks stringify nested mock values, so preserve their key order.
                json.dumps(run["scenario"].get("mocks")),
                run.get("speech"),
                run.get("caller"),
                run["tool_policy"],
                policy,
            ]
        )
        entries[scenario] = (
            {
                "id": id,
                "target": run["target"],
                "outcome": result,
                "project_revision": run["revision"],
                "provenance": run.get("provenance"),
                "planned": run["scenario"]["repeats"],
                "attempts": [a["verdict"] for a in grade["attempts"]] if grade else None,
            },
            setup,
            run["manual"],
        )
    return entries


def regressions(before, after):
    rows = []
    for scenario in dict.fromkeys([*after, *before]):
        old, previous, manual = before.get(scenario, (None, None, False))
        new, current, interactive = after.get(scenario, (None, None, False))
        if not old:
            status = "added"
        elif not new:
            status = "removed"
        elif "pending" in (old["outcome"], new["outcome"]):
            status = "pending"
        elif "incomplete" in (old["outcome"], new["outcome"]):
            status = "incomplete"
        elif manual or interactive:
            status = "interactive"
        elif previous != current:
            status = "setup_changed"
        elif old["outcome"] == new["outcome"]:
            status = "unchanged"
        else:
            status = "regressed" if new["outcome"] == "failed" else "recovered"
        rows.append({"scenario": scenario, "status": status, "before": old, "after": new})
    return rows


VOICE_TIMING_DEFINITION = "pcm-observed-v1"
VOICE_TIMING_CLOCK = "worker-monotonic"
VOICE_TIMING_STAGES = (
    "caller_prepare_ms",
    "caller_end_to_first_audio_ms",
    "reply_packet_span_ms",
    "reply_end_to_recognition_ms",
    "recognition_ms",
)


def voice_timing_comparison(rows, runs):
    modes = {}
    any_voice = any(run.get("mode") in {"audio", "telephony"} for run in runs.values())
    if not any_voice:
        return None
    for row in rows:
        if row["status"] not in {"regressed", "recovered", "unchanged"}:
            continue
        before, after = (runs[row[side]["id"]] for side in ("before", "after"))
        mode = before.get("mode")
        if mode not in {"audio", "telephony"} or after.get("mode") != mode:
            continue
        sides = modes.setdefault(mode, ([], []))
        for run, side in zip((before, after), sides, strict=True):
            for attempt in run["attempts"]:
                measured = attempt.get("voice_timing", {})
                for event in attempt["events"]:
                    if event["kind"] == "agent":
                        side.append(measured.get(str(event["id"]), {}))

    def summarize(replies):
        stages = {}
        for key in VOICE_TIMING_STAGES:
            values = sorted(
                sample[key]
                for sample in replies
                if sample.get("definition") == VOICE_TIMING_DEFINITION
                and sample.get("clock") == VOICE_TIMING_CLOCK
                and type(sample.get(key)) is int
                and sample[key] >= 0
            )
            n = len(values)
            stages[key] = {
                "count": n,
                "p50": values[ceil(n * 0.5) - 1] if n else None,
                "p95": values[ceil(n * 0.95) - 1] if n else None,
            }
        return {"replies": len(replies), "stages": stages}

    return [
        {
            "mode": mode,
            "definition": VOICE_TIMING_DEFINITION,
            "clock": VOICE_TIMING_CLOCK,
            "baseline": summarize(baseline),
            "current": summarize(current),
        }
        for mode, (baseline, current) in sorted(modes.items())
    ]


def github_link(change):
    """Recognize GitHub references without resolving them or contacting a provider."""
    repo = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.{1,2}(?:/|#))[A-Za-z0-9._-]{1,100}"
    number = r"[1-9][0-9]{0,18}"
    sha = r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})"
    ref = change.strip()
    if re.fullmatch(rf"{repo}#{number}", ref):
        return "https://github.com/" + ref.replace("#", "/issues/")
    if re.fullmatch(rf"https://github\.com/{repo}/(?:(?:issues|pull)/{number}|commit/{sha})", ref):
        return ref
    return None
