"""Portable test inputs and immutable revisions in the workspace's history database."""

import csv
import io
import json
import re
from typing import Annotated, Literal

from pydantic import Field, ValidationError, model_validator

from .evaluation import now
from .schema import Name, Scenario, Schema, Text, digest
from .traces import TraceEvent, TraceId

CaseFormat = Literal["csv", "jsonl"]
CaseRevision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
MAX_CASE_SOURCE = 500_000
MAX_CASES = 100
TOKEN = re.compile(r"\{\{(input|expect)\.([a-zA-Z0-9_.-]+)\}\}")


class Case(Schema):
    id: Name
    inputs: dict[Name, Text] = Field(default_factory=dict, max_length=50)
    expected: dict[Name, Text] = Field(default_factory=dict, max_length=50)
    tags: list[Name] = Field(default_factory=list, max_length=20)


class DatasetImport(Schema):
    format: CaseFormat
    source: str = Field(min_length=1, max_length=MAX_CASE_SOURCE)
    previous: CaseRevision | Literal[""] = ""


class DatasetCommit(DatasetImport):
    revision: CaseRevision


class FailureSource(Schema):
    run: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    grade: int = Field(ge=1)
    attempt: int = Field(ge=1)
    checks: list[Text] = Field(min_length=1, max_length=50)


class TraceSource(Schema):
    trace: TraceId
    revision: CaseRevision
    event: TraceEvent


class CuratedCase(Schema):
    case: Case
    source: FailureSource | TraceSource


class Curation(Schema):
    previous: CaseRevision | Literal[""] = ""
    rows: list[CuratedCase] = Field(min_length=1, max_length=20)


class CurationCommit(Curation):
    preview: CaseRevision


class PlanSelection(Schema):
    selection: Name
    dataset: Name | None = None
    dataset_revision: CaseRevision | None = None
    targets: list[Name] = Field(min_length=1, max_length=100)
    attempts: int = Field(default=1, ge=1, le=20)
    change: str = Field(default="", max_length=200)

    @property
    def external_targets(self):
        return set(self.targets) - {"demo", "demo-fixed"}

    @model_validator(mode="after")
    def validate_selection(self):
        if (self.dataset is None) != (self.dataset_revision is None):
            raise ValueError("Choose a dataset and an exact revision together.")
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("Choose distinct targets.")
        return self


class PlanStart(Schema):
    selection: PlanSelection
    preview: CaseRevision
    key: Name
    # Keep existing mock receipts recoverable with their original fingerprints.
    confirm_external: bool = Field(default=False, exclude_if=lambda value: not value)


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


def parse_cases(source, format):
    if len(source) > MAX_CASE_SOURCE or "\x00" in source:
        raise ValueError("Supply case data up to 500,000 characters without NUL bytes.")
    source = source.removeprefix("\ufeff")
    rows = []
    errors = []
    ids = set()

    def add(line, row):
        try:
            case = Case.model_validate(row)
        except ValidationError as exc:
            field = ".".join(str(p) for p in exc.errors()[0]["loc"][:1])
            if field not in {"id", "inputs", "expected", "tags"}:
                field = "case fields"
            errors.append({"line": line, "message": f"Check {field} and the case format."})
            return
        if case.id in ids:
            errors.append({"line": line, "message": "Duplicate case ID."})
            return
        ids.add(case.id)
        case.tags = sorted(set(case.tags))
        rows.append(case.model_dump())

    if format == "csv":
        reader = csv.DictReader(io.StringIO(source, newline=""), strict=True)
        try:
            columns = reader.fieldnames or []
            if (
                "id" not in columns
                or len(columns) != len(set(columns))
                or any(
                    c not in {"id", "tags"}
                    and not re.fullmatch(r"(input|expect)\.[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", c)
                    for c in columns
                )
            ):
                return [], [
                    {"line": 1, "message": "Use unique id, input.*, expect.* and tags columns."}
                ]
            for index, record in enumerate(reader, 1):
                if index > MAX_CASES:
                    errors.append({"line": reader.line_num, "message": "Use at most 100 cases."})
                    break
                if None in record or any(value is None for value in record.values()):
                    errors.append({"line": reader.line_num, "message": "Use one value per column."})
                    continue
                add(
                    reader.line_num,
                    {
                        "id": record["id"],
                        "inputs": {
                            k[6:]: v for k, v in record.items() if k.startswith("input.") and v
                        },
                        "expected": {
                            k[7:]: v for k, v in record.items() if k.startswith("expect.") and v
                        },
                        "tags": record.get("tags", "").split(),
                    },
                )
        except csv.Error:
            errors.append(
                {
                    "line": max(reader.reader.line_num, 1),
                    "message": "Invalid CSV quoting or field size.",
                }
            )
    else:
        count = 0
        for line, text in enumerate(source.split("\n"), 1):
            if not text.strip():
                continue
            count += 1
            if count > MAX_CASES:
                errors.append({"line": line, "message": "Use at most 100 cases."})
                break
            try:
                row = json.loads(text, object_pairs_hook=_unique_fields)
            except (ValueError, RecursionError):
                errors.append(
                    {"line": line, "message": "Expected one JSON object with unique fields."}
                )
                continue
            add(line, row)
    if not rows and not errors:
        errors.append({"line": 1, "message": "Include at least one case."})
    return sorted(rows, key=lambda row: row["id"]), errors


class Datasets:
    def __init__(self, db):
        self.db = db
        db.execute("""
            CREATE TABLE IF NOT EXISTS datasets(
                name TEXT NOT NULL, revision TEXT NOT NULL, created TEXT NOT NULL, cases TEXT NOT NULL,
                PRIMARY KEY(name, revision)
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS case_sources(
                name TEXT NOT NULL, revision TEXT NOT NULL, body TEXT NOT NULL,
                request TEXT UNIQUE, PRIMARY KEY(name, revision)
            )
        """)
        # Earlier readers treat every entry in case_sources as a graded run.
        db.execute("""
            CREATE TABLE IF NOT EXISTS case_trace_sources(
                name TEXT NOT NULL, revision TEXT NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY(name, revision)
            )
        """)

    def list(self):
        return [
            {"name": name, "revision": revision, "created": created, "count": count}
            for name, revision, created, count in self.db.execute("""
                SELECT name, revision, created, json_array_length(cases)
                FROM datasets WHERE rowid IN (SELECT max(rowid) FROM datasets GROUP BY name)
                ORDER BY name
            """)
        ]

    def find(self, name, revision=""):
        row = self.db.execute(
            """SELECT revision, created, cases FROM datasets
            WHERE name=? AND (?='' OR revision=?) ORDER BY rowid DESC LIMIT 1""",
            (name, revision, revision),
        ).fetchone()
        if row is None:
            return None
        return {
            "name": name,
            "revision": row[0],
            "created": row[1],
            "cases": json.loads(row[2]),
            "revisions": [
                r[0]
                for r in self.db.execute(
                    "SELECT revision FROM datasets WHERE name=? ORDER BY rowid DESC", (name,)
                )
            ],
        }

    def get(self, name, revision=""):
        if result := self.find(name, revision):
            return result
        raise ValueError("Choose a saved dataset revision.")

    def _current(self, name, previous):
        current = self.find(name)
        if previous != (current["revision"] if current else ""):
            raise ValueError("The dataset changed. Load its latest revision and preview again.")
        return current["cases"] if current else []

    def preview(self, name, body):
        earlier = self._current(name, body.previous)
        cases, errors = parse_cases(body.source, body.format)
        return self._diff(name, body.previous, earlier, cases, errors)

    def _diff(self, name, revision, earlier, cases, errors):
        before = {case["id"]: case for case in earlier}
        after = {case["id"]: case for case in cases}
        return {
            "name": name,
            "previous": revision,
            "revision": None
            if errors
            else (revision if before == after else digest([name, revision, cases])),
            "cases": cases,
            "errors": errors,
            "added": sorted(after.keys() - before.keys()),
            "removed": sorted(before.keys() - after.keys()),
            "changed": sorted(id for id in before.keys() & after.keys() if before[id] != after[id]),
        }

    def _insert(self, draft, sources=None, request=None):
        name = draft["name"]
        revision = draft["revision"]
        changed = set(draft["changed"]) | set(draft["removed"])
        links = {
            id: source
            for id, source in self.sources(name, draft["previous"], traces=True).items()
            if id not in changed
        }
        links.update(sources or {})
        self.db.execute(
            "INSERT INTO datasets VALUES(?,?,?,?)",
            (
                name,
                revision,
                now(),
                json.dumps(draft["cases"], ensure_ascii=False),
            ),
        )
        traces = {key: item for key, item in links.items() if "trace" in item}
        if traces:
            self.db.execute(
                "INSERT INTO case_trace_sources VALUES(?,?,?)",
                (name, revision, json.dumps(traces)),
            )
            links = {key: item for key, item in links.items() if key not in traces}
        if links or request:
            self.db.execute(
                "INSERT INTO case_sources VALUES(?,?,?,?)",
                (name, revision, json.dumps(links, ensure_ascii=False), request),
            )

    def sources(self, name, revision, traces=False):
        row = self.db.execute(
            "SELECT body FROM case_sources WHERE name=? AND revision=?", (name, revision)
        ).fetchone()
        links = json.loads(row[0]) if row else {}
        if traces:
            row = self.db.execute(
                "SELECT body FROM case_trace_sources WHERE name=? AND revision=?", (name, revision)
            ).fetchone()
            if row:
                links.update(json.loads(row[0]))
        return links

    def curate_preview(self, name, body, validate_source):
        earlier = self._current(name, body.previous)
        cases = earlier.copy()
        ids = {case["id"] for case in earlier}
        intents = {_intent(case) for case in earlier}
        errors = []
        sources = {}
        for line, item in enumerate(body.rows, 1):
            case = item.case.model_dump()
            case["tags"] = sorted(set(case["tags"]))
            intent = _intent(case)
            if case["id"] in ids:
                errors.append({"line": line, "message": "This case ID is already in use."})
            elif intent in intents:
                errors.append(
                    {"line": line, "message": "This intent and expectation already exist."}
                )
            elif not case["inputs"] or not case["expected"]:
                errors.append(
                    {"line": line, "message": "Enter fictional input and expected values."}
                )
            elif not validate_source(item.source):
                message = (
                    "Choose an event from a trace imported in this workspace."
                    if isinstance(item.source, TraceSource)
                    else "Choose checks from a saved failed attempt."
                )
                errors.append({"line": line, "message": message})
            else:
                cases.append(case)
                ids.add(case["id"])
                intents.add(intent)
                sources[case["id"]] = item.source.model_dump()
        if len(cases) > MAX_CASES:
            errors.append({"line": 0, "message": "Use at most 100 cases in a dataset."})
        elif len(json.dumps(cases, ensure_ascii=False, separators=(",", ":"))) > MAX_CASE_SOURCE:
            errors.append({"line": 0, "message": "Keep the dataset within 500,000 characters."})
        cases.sort(key=lambda case: case["id"])
        draft = self._diff(name, body.previous, earlier, cases, errors)
        draft["preview"] = digest([draft["revision"], sources]) if not errors else None
        return draft, sources

    def curate_commit(self, name, body, validate_source):
        request = digest([name, body.model_dump()])
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            saved = self.db.execute(
                "SELECT revision FROM case_sources WHERE request=?", (request,)
            ).fetchone()
            if saved:
                return self.get(name, saved[0])
            draft, sources = self.curate_preview(name, body, validate_source)
            if draft["preview"] != body.preview:
                raise ValueError("The curation changed or has errors. Preview it again.")
            self._insert(draft, sources, request)
        return self.get(name, draft["revision"])

    def commit(self, name, body):
        with self.db:
            # Serialize the compare-and-swap even if two processes open a workspace.
            self.db.execute("BEGIN IMMEDIATE")
            current = self.find(name)
            if current and current["revision"] == body.revision:
                cases, errors = parse_cases(body.source, body.format)
                if not errors and current["cases"] == cases:
                    return current
            draft = self.preview(name, body)
            if draft["revision"] != body.revision:
                raise ValueError("The import changed or has errors. Preview it again.")
            self._insert(draft)
        return self.get(name, body.revision)


def _intent(case):
    return digest(
        [
            {key: " ".join(value.casefold().split()) for key, value in case[group].items()}
            for group in ("inputs", "expected")
        ]
    )


def materialize(template, dataset, case):
    def literal(value, source):
        def replace(match):
            role, key = match.groups()
            if role != source or key not in fields[source]:
                raise ValueError(f"Case {case['id']} is missing a value for {role}.{key}.")
            return fields[source][key]

        return TOKEN.sub(replace, value)

    fields = {"input": case["inputs"], "expect": case["expected"]}
    resolved = template.model_dump()
    resolved["id"] = "case-" + digest([dataset, template.id, case["id"]])[:32]
    resolved["name"] = f"{template.name[:7900]} · {case['id']}"
    resolved["turns"] = [literal(turn, "input") for turn in template.turns]
    for check in resolved["checks"]:
        if check["kind"] in {"contains", "argument", "result"}:
            check["expect"] = literal(check["expect"], "expect")
    try:
        return Scenario.model_validate(resolved)
    except ValidationError:
        raise ValueError(f"Case {case['id']} produces an invalid scenario.") from None
