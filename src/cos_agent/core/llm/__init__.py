"""Model providers behind one small interface, so the agent loop is provider-neutral.

Each provider keeps conversation history in its own native message format; a stored
session records which provider wrote it and is never replayed to a different one.
"""

from cos_agent.core.llm.base import (
    LLMConnectionError,
    LLMError,
    LLMProvider,
    LLMRateLimitError,
    LLMResponse,
    StopReason,
    ToolCall,
    ToolOutcome,
    Usage,
)
from cos_agent.core.llm.factory import build_provider, resolve_provider_name

__all__ = [
    "LLMConnectionError",
    "LLMError",
    "LLMProvider",
    "LLMRateLimitError",
    "LLMResponse",
    "StopReason",
    "ToolCall",
    "ToolOutcome",
    "Usage",
    "build_provider",
    "resolve_provider_name",
]
