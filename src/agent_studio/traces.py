"""Redacted trace file format for offline evidence exchange."""

import json
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .schema import Schema, digest

TRACE_LIMIT = 65536
# An interrupted attempt can save two caller turns after the 500-event reply cap.
TRACE_EVENT_LIMIT = 502
TraceId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]


class TraceEvent(Schema):
    id: int = Field(ge=1, le=TRACE_EVENT_LIMIT)
    parent: int | None = Field(default=None, ge=1, le=TRACE_EVENT_LIMIT)
    turn: int = Field(ge=1, le=50)
    kind: Literal["caller", "agent", "tool", "result", "recognition", "generated", "interruption"]


class TraceFile(Schema):
    version: int = Field(strict=True, ge=1, le=1)
    scope: Literal["workspace"]
    trace: TraceId
    events: list[TraceEvent] = Field(min_length=1, max_length=TRACE_EVENT_LIMIT)

    @model_validator(mode="after")
    def event_lineage(self):
        seen = set()
        for event in self.events:
            if event.id in seen or (event.parent is not None and event.parent not in seen):
                raise ValueError("Trace event IDs must be unique and parents must precede children")
            seen.add(event.id)
        return self

    def preview(self, duplicate):
        return {
            "file": self.model_dump(),
            "revision": digest(self.model_dump()),
            "duplicate": duplicate,
        }


def trace_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate trace fields")
    return result


def read_trace(data):
    return TraceFile.model_validate(json.loads(data, object_pairs_hook=trace_fields))


def redacted_report(run, number):
    if run["busy"] or not 1 <= number <= len(run["attempts"]):
        raise ValueError("Choose a saved attempt after the run finishes.")
    attempt = run["attempts"][number - 1]
    events = []
    caller = {}
    for event in attempt["events"]:
        if event["kind"] == "caller":
            caller[event["turn"]] = event["id"]
        events.append(
            TraceEvent(
                id=event["id"],
                parent=caller.get(event["turn"]) if event["kind"] != "caller" else None,
                turn=event["turn"],
                kind=event["kind"],
            )
        )
    if not events:
        raise ValueError("This attempt has no recorded trace events.")
    return TraceFile(
        version=1,
        scope="workspace",
        trace=digest(["redacted trace v1", run["id"], number])[:32],
        events=events,
    ).model_dump()
