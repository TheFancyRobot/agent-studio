"""One shared dispatch for a trusted GitHub workflow, including fresh runner retries."""

from .schema import digest
from .team import connect
from .verification import GateResult, decision


def exchange(query, params):
    try:
        import psycopg
    except ImportError:
        raise ValueError("Shared checks require the team extra.") from None
    try:
        with connect("agent-studio-actions") as db:
            row = db.execute(query, params).fetchone()
        if not row:
            raise ValueError("Shared check unavailable.")
        return row
    except psycopg.Error:
        raise ValueError("Shared check unavailable.") from None


def claim(approval, key, size):
    fingerprint = digest(approval.model_dump(exclude={"report"}))
    ticket, code, passed, failed, incomplete = exchange(
        "SELECT * FROM studio.claim_github_check(%s,%s,%s,%s)",
        (
            approval.organization,
            approval.repository_id,
            bytes.fromhex(key),
            bytes.fromhex(fingerprint),
        ),
    )
    if ticket:
        return ticket, None
    if code not in (0, 1, 2):
        # An earlier runner may already have started calls. Never take its place.
        raise ValueError("Shared check has no confirmed result.")
    if passed is not None and approval.report == "counts":
        result = GateResult(
            decision=decision(failed, 0, incomplete, approval.incomplete),
            policy=approval.incomplete,
            passed=passed,
            failed=failed,
            incomplete=incomplete,
            pending=0,
        )
        if passed + failed + incomplete != size or result.exit_code() != code:
            raise ValueError("Inconsistent shared result.")
        print(result.model_dump_json())
    return None, code


def finish(ticket, result, publish):
    counts = (result.passed, result.failed, result.incomplete) if publish else (None, None, None)
    (shared,) = exchange(
        "SELECT studio.finish_github_check(%s,%s,%s,%s,%s)",
        (ticket, result.exit_code(), *counts),
    )
    if shared is None:
        raise ValueError("Shared result not confirmed.")
    return shared
