"""Public backend adapter contract. Factories create isolated sessions."""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from .schema import Name, PrefixMessage, Schema, Text

SDK_VERSION = 1
MAX_EVENT_SIZE = 128000


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    kind: Literal["agent", "tool", "result", "recognition", "generated", "interruption"]
    text: str = Field(default="", max_length=64000)
    name: str = ""
    data: dict[str, JsonValue] = {}


class Session(Protocol):
    async def start(self) -> None: ...
    def turn(self, text: str) -> AsyncIterator[Event]: ...
    async def close(self) -> None: ...


class DecisionSession(Session, Protocol):
    def decide(self, prefix: list[PrefixMessage], text: str) -> AsyncIterator[Event]: ...


@dataclass(frozen=True)
class Adapter:
    factory: Callable[[], Session]
    version: str
    api: int = SDK_VERSION
    tools_visible: bool = False
    tool_policy: Literal["mock", "external", "none"] = "external"
    mode: Literal["text", "audio", "telephony"] = "text"
    mock_tools: tuple[str, ...] = ()
    mock_factory: Callable[[dict[str, dict[str, JsonValue]]], Session] | None = None
    acoustic_fixtures: bool = field(default=False, repr=False)
    decision_prefix: bool = False

    @property
    def supports_decisions(self):
        return (
            self.decision_prefix
            and self.mode == "text"
            and self.tool_policy == "mock"
            and self.tools_visible
            and self.mock_factory is not None
        )


@dataclass(frozen=True)
class Inference:
    """One operator-selected model. Complete receives chat messages and a JSON mode flag."""

    complete: Callable[[list[dict[str, str]], bool], Awaitable[str]]
    version: str
    api: int = SDK_VERSION


class Judgment(Schema):
    outcome: Literal["pass", "fail", "inconclusive"]
    reason: Text
    evidence: list[int] = Field(max_length=100)


class Evaluator(Protocol):
    api: Literal[1]
    version: str

    async def evaluate(
        self, rule: dict[str, JsonValue], events: list[dict[str, JsonValue]]
    ) -> Judgment: ...


class Judge(Protocol):
    api: Literal[1]
    version: str

    async def judge(self, criterion: str, events: list[dict[str, JsonValue]]) -> Judgment: ...


class Simulator(Protocol):
    api: Literal[1]
    version: str

    async def next_turn(self, persona: str, events: list[dict[str, JsonValue]]) -> str | None: ...


class Reporter(Protocol):
    api: Literal[1]
    version: str

    async def render(self, results: list[dict[str, JsonValue]]) -> str: ...


class Integration(Protocol):
    api: Literal[1]
    version: str

    async def publish(self, report: str, request_id: str) -> None: ...


Capability = Literal[
    "target", "inference", "evaluator", "judge", "simulator", "reporter", "integration"
]
PluginId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class Manifest(Schema):
    id: PluginId
    version: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.+_-]{0,63}$")
    sdk_min: int = Field(ge=1)
    sdk_max: int = Field(ge=1)
    capabilities: list[Capability] = Field(min_length=1, max_length=7)
    settings: dict[Name, Literal["string", "integer", "number", "boolean", "secret"]] = Field(
        max_length=64
    )
    dependencies: list[Name] = Field(max_length=64)
    access: list[Literal["network", "credentials", "files", "microphone", "evidence"]] = Field(
        max_length=5
    )

    @model_validator(mode="after")
    def valid(self):
        if self.sdk_min > self.sdk_max:
            raise ValueError("Invalid SDK range")
        for values in (self.capabilities, self.dependencies, self.access):
            if len(set(values)) != len(values):
                raise ValueError("Duplicate manifest entry")
        return self
