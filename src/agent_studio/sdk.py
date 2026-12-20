"""Public backend adapter contract. Factories create isolated sessions."""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue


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


@dataclass(frozen=True)
class Adapter:
    factory: Callable[[], Session]
    version: str
    api: int = 1
    tools_visible: bool = False
    tool_policy: Literal["mock", "external", "none"] = "external"
    mode: Literal["text", "audio", "telephony"] = "text"
    mock_tools: tuple[str, ...] = ()
    mock_factory: Callable[[dict[str, dict[str, JsonValue]]], Session] | None = None


@dataclass(frozen=True)
class Inference:
    """One operator-selected model. Complete receives chat messages and a JSON mode flag."""

    complete: Callable[[list[dict[str, str]], bool], Awaitable[str]]
    version: str
    api: int = 1
