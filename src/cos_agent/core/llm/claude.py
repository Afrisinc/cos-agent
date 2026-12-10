"""Claude provider (Anthropic Messages API).

Prompt caching on the system prompt and conversation, adaptive thinking with an explicit
effort level, and the optional server-side refusal fallback.
"""

from __future__ import annotations

from typing import Any

import anthropic

from cos_agent.core.llm.base import (
    LLMConnectionError,
    LLMError,
    LLMRateLimitError,
    LLMResponse,
    StopReason,
    ToolCall,
    ToolOutcome,
    Usage,
)

FALLBACK_BETA = "server-side-fallback-2026-07-01"

_STOP = {
    "end_turn": StopReason.END,
    "stop_sequence": StopReason.END,
    "tool_use": StopReason.TOOL_USE,
    "max_tokens": StopReason.MAX_TOKENS,
    "refusal": StopReason.REFUSAL,
    "pause_turn": StopReason.PAUSE,
}


class ClaudeProvider:
    name = "claude"
    label = "Claude"

    def __init__(
        self,
        client: anthropic.AsyncAnthropic,
        model: str,
        effort: str,
        max_tokens: int,
        refusal_fallback: bool,
    ) -> None:
        self._client = client
        self._model = model
        self._effort = effort
        self._max_tokens = max_tokens
        self._refusal_fallback = refusal_fallback

    async def complete(
        self, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]
    ) -> LLMResponse:
        params: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            # Breakpoint on the stable prefix (tools + system).
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "tools": [{**t, "strict": True} for t in tools],
            "messages": messages,
            "output_config": {"effort": self._effort},
            "cache_control": {"type": "ephemeral"},  # auto-cache the growing conversation
        }
        if self._refusal_fallback:
            params["betas"] = [FALLBACK_BETA]
            params["fallbacks"] = "default"

        try:
            response = await self._client.beta.messages.create(**params)
        except anthropic.RateLimitError as exc:
            raise LLMRateLimitError("Claude is rate-limiting requests", 429) from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Claude API error: {exc.message}", exc.status_code) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMConnectionError("Cannot reach the Claude API") from exc

        usage = response.usage
        return LLMResponse(
            stop=_STOP.get(response.stop_reason or "", StopReason.END),
            text="\n".join(b.text for b in response.content if b.type == "text").strip(),
            model=response.model,
            usage=Usage(
                input=usage.input_tokens or 0,
                output=usage.output_tokens or 0,
                cache_read=usage.cache_read_input_tokens or 0,
                cache_write=usage.cache_creation_input_tokens or 0,
            ),
            # Full content (thinking, fallback and tool_use blocks), unchanged.
            assistant_message={
                "role": "assistant",
                "content": [b.to_dict() for b in response.content],
            },
            tool_calls=[
                ToolCall(b.id, b.name, dict(b.input))
                for b in response.content
                if b.type == "tool_use"
            ],
            request_id=getattr(response, "_request_id", None),
        )

    def user_message(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": text}

    def tool_results(self, outcomes: list[ToolOutcome]) -> list[dict[str, Any]]:
        # All results in ONE user message, matching tool_use ids.
        return [
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": o.call_id,
                        "content": o.content,
                        "is_error": o.is_error,
                    }
                    for o in outcomes
                ],
            }
        ]
