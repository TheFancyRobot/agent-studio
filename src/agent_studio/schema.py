import hashlib
import json
from functools import cached_property
from typing import Annotated, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

Name = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Check(Schema):
    name: Text
    kind: Literal[
        "contains",
        "tool",
        "forbidden_tool",
        "argument",
        "result",
        "judge",
        "latency",
        "interruption",
        "manual",
        "evaluator",
    ]
    expect: Text
    tool: Name | None = None
    field: Name | None = None
    turn: int | None = Field(default=None, ge=1, le=50)
    required: bool = True
    critical: bool = False

    @model_validator(mode="after")
    def validate_check(self):
        if self.kind in {"tool", "forbidden_tool", "argument", "result"} and not self.tool:
            raise ValueError("Choose a tool")
        if self.kind == "forbidden_tool" and self.expect != "absent":
            raise ValueError("Forbidden tool checks expect absent")
        if self.kind in {"argument", "result"} and not self.field:
            raise ValueError("Choose a field")
        if self.kind == "interruption" and self.expect != "reported":
            raise ValueError("Interruption checks expect reported")
        if self.kind == "latency" and not (
            self.expect.isascii() and self.expect.isdigit() and len(self.expect) < 10
        ):
            raise ValueError("Use milliseconds as a string")
        if self.critical and not self.required:
            raise ValueError("Critical checks must be required")
        return self


class Interruption(Schema):
    turn: int = Field(ge=2, le=50)
    after_ms: int = Field(ge=0, le=10000)


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


def unique_checks(checks):
    if len({c.name for c in checks}) != len(checks):
        raise ValueError("Check names must be unique")
    return checks


Turns = Annotated[list[Text], Field(min_length=1, max_length=50)]
Checks = Annotated[list[Check], Field(max_length=50), AfterValidator(unique_checks)]


class CallerProfile(Schema):
    behavior: Literal["correction", "brevity", "handoff"]
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=7800)]
    max_turns: int = Field(default=6, ge=1, le=50)

    def instructions(self):
        instruction = {
            "correction": "If a detail is wrong, correct it once and retain the requested outcome.",
            "brevity": "Reply in a short phrase or sentence and give only requested information.",
            "handoff": "If a handoff is appropriate, request it once and keep the original request.",
        }[self.behavior]
        return self.goal + "\nCaller behavior: " + instruction


class AcousticCondition(Schema):
    fixture: Literal["quiet", "noise", "narrowband"]
    version: Literal["pcm-v1"] = "pcm-v1"
    seed: int = Field(default=0, ge=0, le=4294967295)

    @model_validator(mode="after")
    def check_seed(self):
        if self.seed and self.fixture != "noise":
            raise ValueError("Only the noise fixture takes a seed")
        return self


class PrefixMessage(Schema):
    role: Literal["caller", "agent"]
    text: Text


class ScenarioDefinition(Schema):
    id: Name
    name: Text
    target: Name
    turns: Turns | Name
    checks: Checks | Name
    mocks: dict[Name, dict[str, JsonValue]] | None = Field(
        default=None, min_length=1, max_length=50, exclude_if=lambda value: value is None
    )
    decision_prefix: list[PrefixMessage] | None = Field(
        default=None, min_length=2, max_length=20, exclude_if=lambda value: value is None
    )
    interrupt: Interruption | None = None
    acoustics: AcousticCondition | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    persona: Text | None = None
    caller_profile: Name | None = Field(default=None, exclude_if=lambda value: value is None)
    max_turns: int = Field(default=6, ge=1, le=50)
    repeats: int = Field(default=1, ge=1, le=20)
    threshold: float = Field(default=1.0, gt=0, le=1)

    @field_validator("mocks")
    @classmethod
    def mock_responses(cls, value):
        if value is None or len(json.dumps(value, allow_nan=False)) > 64000:
            raise ValueError("Supply tool response objects up to 64,000 characters in total")
        pending = [value]
        while pending:
            item = pending.pop()
            if isinstance(item, dict):
                pending.extend(item.values())
            elif isinstance(item, list):
                pending.extend(item)
            elif isinstance(item, (int, float)) and abs(item) > 2**53 - 1:
                raise ValueError("Quote mock numbers outside the safe integer range as strings.")
        return value


class Scenario(ScenarioDefinition):
    turns: Turns
    checks: Checks
    caller_profile_revision: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def interruption_in_script(self):
        if self.decision_prefix and (
            len(self.turns) != 1
            or self.persona
            or self.interrupt
            or self.mocks is None
            or len(self.decision_prefix) % 2
            or any(
                message.role != ("agent" if i % 2 else "caller")
                for i, message in enumerate(self.decision_prefix)
            )
        ):
            raise ValueError(
                "A decision test needs alternating caller and agent prefix messages, "
                "a single candidate turn, and mock tool responses."
            )
        if self.interrupt and (
            self.interrupt.turn > len(self.turns)
            or (self.persona and self.interrupt.turn > self.max_turns)
        ):
            raise ValueError(
                "Choose an interrupting turn within the scripted caller turns and budget"
            )
        return self


class Project(Schema):
    version: Literal[1]
    project: Text
    fixtures: dict[Name, Turns] = {}
    rubrics: dict[Name, Annotated[Checks, Field(min_length=1)]] = {}
    caller_profiles: dict[Name, CallerProfile] = Field(
        default_factory=dict, max_length=50, exclude_if=lambda value: not value
    )
    scenarios: list[ScenarioDefinition] = Field(max_length=100)
    suites: dict[Name, list[Name]] = {}

    @cached_property
    def resolved(self) -> dict[str, Scenario]:
        result = {}
        for spec in self.scenarios:
            data = spec.model_dump(exclude_none=True)
            if isinstance(spec.turns, str):
                if spec.turns not in self.fixtures:
                    raise ValueError(f"Unknown fixture {spec.turns} in {spec.id}")
                data["turns"] = self.fixtures[spec.turns]
            if isinstance(spec.checks, str):
                if spec.checks not in self.rubrics:
                    raise ValueError(f"Unknown rubric {spec.checks} in {spec.id}")
                data["checks"] = self.rubrics[spec.checks]
            if spec.caller_profile:
                if spec.persona:
                    raise ValueError(f"Choose a caller profile or inline persona in {spec.id}")
                profile = self.caller_profiles.get(spec.caller_profile)
                if profile is None:
                    raise ValueError(f"Unknown caller profile {spec.caller_profile} in {spec.id}")
                data.update(
                    persona=profile.instructions(),
                    max_turns=profile.max_turns,
                    caller_profile_revision=digest(profile.model_dump()),
                )
            result[spec.id] = Scenario.model_validate(data)
        return result

    @model_validator(mode="after")
    def references(self):
        ids = self.resolved.keys()
        if len(ids) != len(self.scenarios) or ids & self.suites.keys():
            raise ValueError("Scenario and suite IDs must be unique")
        for members in self.suites.values():
            if not members or not set(members) <= ids or len(set(members)) != len(members):
                raise ValueError("Invalid suite members")
        return self


class Loader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("YAML aliases are unsupported")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("Duplicate YAML key")
        return result


def parse(source: str):
    if len(source) > 256000:
        raise ValueError("Project exceeds 256,000 characters")
    return Project.model_validate(yaml.load(source, Loader))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()
