"""Provider-neutral types used by the agent loop."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Protocol


class StopReason(enum.StrEnum):
    END = "end"  # final answer
    TOOL_USE = "tool_use"  # wants tools run
    MAX_TOKENS = "max_tokens"  # cut off
    REFUSAL = "refusal"  # declined by safety systems
    PAUSE = "pause"  # server paused a long turn; send history back to continue


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class Usage:
    """Token counts. `input` excludes cached tokens on every provider."""

    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0


@dataclass(slots=True)
class LLMResponse:
    stop: StopReason
    text: str
    model: str
    usage: Usage
    # The assistant turn in the provider's native format, appended to history unchanged.
    assistant_message: dict[str, Any]
    tool_calls: list[ToolCall] = field(default_factory=list)
    request_id: str | None = None


class LLMError(Exception):
    """A provider call failed in a way the user should hear about."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class LLMRateLimitError(LLMError):
    pass


class LLMConnectionError(LLMError):
    pass


class LLMProvider(Protocol):
    name: str  # "claude" | "openai", stored on each session
    label: str  # human-friendly, used in messages to the owner

    async def complete(
        self, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]
    ) -> LLMResponse:
        """One model call. `tools` are neutral specs: name, description, input_schema."""

    def user_message(self, text: str) -> dict[str, Any]:
        """A user turn in this provider's format."""

    def tool_results(self, outcomes: list[ToolOutcome]) -> list[dict[str, Any]]:
        """Messages carrying tool results back to the model, in call order."""
