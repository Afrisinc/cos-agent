"""Tool abstraction: every capability the agent has is a `Tool` with an explicit risk level."""

from __future__ import annotations

import enum
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cos_agent.config import Settings


class Risk(enum.StrEnum):
    """How much damage a tool can do. Drives the approval gate."""

    READ = "read"  # reads data; runs freely
    INTERNAL = "internal"  # writes only to the agent's own memory; runs freely, audited
    EXTERNAL = "external"  # changes something outside the agent; ALWAYS needs owner approval


@dataclass(frozen=True, slots=True)
class ToolContext:
    settings: Settings
    actor: str  # who triggered the run: "owner", "job:morning_brief", "webhook:alertmanager"


Handler = Callable[[dict[str, Any], ToolContext], Awaitable[str]]


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Handler
    risk: Risk = Risk.READ
    # Results from outside systems are fenced as untrusted data before the model sees them.
    untrusted_output: bool = False
    # Renders a one-line, human-readable summary for approval prompts.
    summarize: Callable[[dict[str, Any]], str] | None = field(default=None)
    # Checks the model's input before anything runs or is queued for approval.
    # Raise ToolError with a message the model can act on.
    validate: Callable[[dict[str, Any]], None] | None = field(default=None)

    @property
    def requires_approval(self) -> bool:
        return self.risk is Risk.EXTERNAL

    def to_api(self) -> dict[str, Any]:
        """Provider-neutral spec; each provider adds its own strict-mode flag."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }

    def describe_call(self, tool_input: dict[str, Any]) -> str:
        if self.summarize:
            return self.summarize(tool_input)
        return f"{self.name}({tool_input})"


def schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    """Build a strict JSON schema object (all listed properties required, no extras)."""
    return {
        "type": "object",
        "properties": properties,
        "required": required if required is not None else list(properties),
        "additionalProperties": False,
    }


class ToolError(Exception):
    """Raised by a handler for an expected failure; the message is shown to the model."""
