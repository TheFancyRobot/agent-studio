"""A release gate evaluates the original launch, independent of later rejudging."""

import json
import re
from collections import Counter
from math import ceil
from typing import Literal

from pydantic import Field, field_validator

from .schema import Name, Schema, digest

Incomplete = Literal["block", "warn"]


class GatePolicy(Schema):
    incomplete: Incomplete = "block"
    suites: dict[Name, Incomplete] = Field(default_factory=dict)


class GitHubApproval(Schema):
    organization: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,62}$")
    repository_id: str = Field(pattern=r"^[1-9][0-9]*$")
    commit: str = Field(pattern=r"^[0-9a-f]{40}([0-9a-f]{24})?$")
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    suite: Name
    target: Name
    incomplete: Incomplete = "block"
    report: Literal["status", "counts"] = "status"

    @field_validator("organization")
    @classmethod
    def explicit_organization(cls, value):
        # Only a missing field selects local mode. A template can supply null by mistake.
        if value is None:
            raise ValueError("Set a team organization or omit the field for local checks.")
        return value


class GateResult(Schema):
    decision: Literal["pass", "warn", "block", "pending"]
    policy: Incomplete
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    incomplete: int = Field(ge=0)
    pending: int = Field(ge=0)

    def exit_code(self):
        if self.failed:
            return 1
        return 0 if self.decision in ("pass", "warn") else 2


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
        deployments = [part.get("deployment_check") for part in run["attempts"]]
        entries[scenario] = (
            {
                "id": id,
                "target": run["target"],
                "outcome": result,
                "project_revision": run["revision"],
                "provenance": run.get("provenance"),
                **({"deployment_checks": deployments} if any(deployments) else {}),
                "planned": run["scenario"]["repeats"],
                "attempts": [a["verdict"] for a in grade["attempts"]] if grade else None,
                **(
                    {"case": {k: run["case"][k] for k in ("id", "dataset", "revision", "template")}}
                    if run.get("case")
                    else {}
                ),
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


def voice_measurements(run):
    mode = run.get("mode")
    if mode not in {"audio", "telephony"}:
        return None
    replies = 0
    stages = {key: [] for key in VOICE_TIMING_STAGES}
    for attempt in run["attempts"]:
        measured = attempt.get("voice_timing", {})
        for event in attempt["events"]:
            if event["kind"] != "agent":
                continue
            replies += 1
            sample = measured.get(str(event["id"]), {})
            if (
                sample.get("definition") != VOICE_TIMING_DEFINITION
                or sample.get("clock") != VOICE_TIMING_CLOCK
            ):
                continue
            for key, values in stages.items():
                value = sample.get(key)
                if type(value) is int and value >= 0:
                    values.append(value)
    condition = run.get("scenario", {}).get("acoustics") or {}
    fixture = condition.get("fixture", "")
    version = condition.get("version", "")
    seed = condition.get("seed", 0) if fixture == "noise" else 0
    return (mode, run["target"], run["adapter"], fixture, version, seed), replies, stages


def percentiles(values):
    ordered = sorted(values)
    n = len(ordered)
    return {
        "count": n,
        "p50": ordered[ceil(n * 0.5) - 1] if n else None,
        "p95": ordered[ceil(n * 0.95) - 1] if n else None,
    }


def voice_timing_comparison(rows, measurements):
    if not measurements:
        return None
    cohorts = {}
    for row in rows:
        if row["status"] not in {"regressed", "recovered", "unchanged"}:
            continue
        before, after = (measurements.get(row[side]["id"]) for side in ("before", "after"))
        # Same mode alone does not guarantee the same reply boundary.
        if not before or not after or before[0] != after[0]:
            continue
        baseline, current = cohorts.setdefault(before[0], ([], []))
        baseline.append(before)
        current.append(after)

    def summarize(members):
        stages = {
            key: percentiles(value for _, _, samples in members for value in samples[key])
            for key in VOICE_TIMING_STAGES
        }
        return {"replies": sum(replies for _, replies, _ in members), "stages": stages}

    return [
        {
            "mode": mode,
            "target": target,
            "adapter": adapter,
            "definition": VOICE_TIMING_DEFINITION,
            "clock": VOICE_TIMING_CLOCK,
            **(
                {"acoustics": {"fixture": fixture, "version": version, "seed": seed}}
                if fixture
                else {}
            ),
            "baseline": summarize(baseline),
            "current": summarize(current),
        }
        for (mode, target, adapter, fixture, version, seed), (baseline, current) in sorted(
            cohorts.items()
        )
    ]


def release_trends(runs):
    cohorts = {}
    for run in runs:
        scenario = run["scenario"]
        # A later regrade can occupy grades[0] after the original grading was interrupted.
        policy = run["policy"] if run["graded"] else None
        verdicts = run["verdicts"] if run["graded"] else []
        if policy and not any(check["kind"] == "judge" for check in policy["checks"]):
            policy = {key: value for key, value in policy.items() if key not in {"judge", "prompt"}}
        criterion = digest(
            [
                policy,
                {
                    k: v
                    for k, v in scenario.items()
                    if k not in {"name", "repeats", "target", "mocks"}
                },
                json.dumps(scenario.get("mocks")),
            ]
        )
        key = {
            "dataset": run["dataset"],
            "revision": run["revision"],
            "case": run["case_id"],
            "template": run["template"],
            "target": run["target"],
            "environment": run["environment"],
            "mode": run["mode"],
            "adapter": run["adapter"],
            "criterion": criterion,
            "metric": "original-attempt-verdict-v1",
        }
        cohort_id = digest([key, run["speech"], run["caller"], run["tools"]])
        cohort = cohorts.setdefault(
            cohort_id, {**key, "id": cohort_id, "graded": bool(run["graded"]), "releases": {}}
        )
        release = cohort["releases"].setdefault(
            run["change"],
            {
                "change": run["change"],
                "latest": run["started"],
                "runs": [],
                "planned": 0,
                "missing": 0,
                "unjudged": 0,
                "errors": 0,
                "cancelled": 0,
                "reply_ms": [],
                "passed": 0,
                "failed": 0,
                "inconclusive": 0,
            },
        )
        release["runs"].append({"id": run["id"], "has_attempts": bool(run["attempted"])})
        release["planned"] += scenario["repeats"]
        release["missing"] += scenario["repeats"] - run["attempted"]
        release["unjudged"] += run["attempted"] - len(verdicts)
        release["errors"] += run["execution"] == "error"
        release["cancelled"] += run["execution"] == "cancelled"
        release["reply_ms"].extend(run["reply_ms"])
        for verdict in verdicts:
            bucket = {"pass": "passed", "fail": "failed", "inconclusive": "inconclusive"}.get(
                verdict, "unjudged"
            )
            release[bucket] += 1
    for cohort in cohorts.values():
        series = list(cohort["releases"].values())
        for item in series:
            times = item["reply_ms"]
            item["reply_ms"] = {
                "replies": len(times),
                **percentiles(t for t in times if type(t) is int and t >= 0),
            }
            item["unstable"] = bool(item["passed"] and item["failed"])
        cohort["releases"] = series
    return list(cohorts.values())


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
