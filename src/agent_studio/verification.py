"""A release gate evaluates the original launch, independent of later rejudging."""

import re
from collections import Counter
from typing import Literal

from pydantic import Field

from .schema import Name, Schema

Incomplete = Literal["block", "warn"]


class GatePolicy(Schema):
    incomplete: Incomplete = "block"
    suites: dict[Name, Incomplete] = Field(default_factory=dict)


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


def report(results, policy):
    counts = Counter(results)
    if not counts or set(counts) - {"failed", "passed", "incomplete", None}:
        raise ValueError("Invalid launch evidence.")
    if counts["failed"]:
        decision = "block"
    elif counts[None]:
        decision = "pending"
    elif counts["incomplete"]:
        decision = policy
    else:
        decision = "pass"
    return {
        "decision": decision,
        "policy": policy,
        "passed": counts["passed"],
        "failed": counts["failed"],
        "incomplete": counts["incomplete"],
        "pending": counts[None],
    }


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
