"""OpenAI provider (Chat Completions API), used when Claude isn't configured.

OPENAI_API_KEY is read by the SDK from the environment. OpenAI caches long prompt
prefixes automatically; `prompt_cache_key` keeps this agent's requests together.
"""

from __future__ import annotations

import json
from typing import Any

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

_STOP = {
    "stop": StopReason.END,
    "tool_calls": StopReason.TOOL_USE,
    "function_call": StopReason.TOOL_USE,
    "length": StopReason.MAX_TOKENS,
    "content_filter": StopReason.REFUSAL,
}


class OpenAIProvider:
    name = "openai"
    label = "OpenAI"

    def __init__(
        self,
        client: Any,  # openai.AsyncOpenAI (optional dependency)
        model: str,
        max_tokens: int,
        reasoning_effort: str | None,
    ) -> None:
        self._client = client
        self._model = model
        self._max_tokens = max_tokens
        self._reasoning_effort = reasoning_effort

    async def complete(
        self, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]
    ) -> LLMResponse:
        import openai

        params: dict[str, Any] = {
            "model": self._model,
            "max_completion_tokens": self._max_tokens,
            "messages": [{"role": "system", "content": system}, *messages],
            "prompt_cache_key": "cos-agent",
        }
        if tools:
            params["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["input_schema"],
                        "strict": True,
                    },
                }
                for t in tools
            ]
        if self._reasoning_effort:  # only for reasoning models
            params["reasoning_effort"] = self._reasoning_effort

        try:
            response = await self._client.chat.completions.create(**params)
        except openai.RateLimitError as exc:
            raise LLMRateLimitError("OpenAI is rate-limiting requests", 429) from exc
        except openai.APIStatusError as exc:
            raise LLMError(f"OpenAI API error: {exc.message}", exc.status_code) from exc
        except openai.APIConnectionError as exc:
            raise LLMConnectionError("Cannot reach the OpenAI API") from exc

        choice = response.choices[0]
        message = choice.message
        stop = _STOP.get(choice.finish_reason or "", StopReason.END)
        if message.refusal:
            stop = StopReason.REFUSAL

        calls: list[ToolCall] = []
        raw_calls: list[dict[str, Any]] = []
        for tc in message.tool_calls or []:
            if tc.type != "function":
                continue
            raw_calls.append(
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
            )
            calls.append(ToolCall(tc.id, tc.function.name, _parse_args(tc.function.arguments)))

        assistant: dict[str, Any] = {"role": "assistant", "content": message.content}
        if raw_calls:
            assistant["tool_calls"] = raw_calls

        usage = response.usage
        cached = 0
        if usage and usage.prompt_tokens_details:
            cached = usage.prompt_tokens_details.cached_tokens or 0
        return LLMResponse(
            stop=stop,
            text=(message.content or "").strip(),
            model=response.model,
            usage=Usage(
                input=(usage.prompt_tokens - cached) if usage else 0,
                output=usage.completion_tokens if usage else 0,
                cache_read=cached,
            ),
            assistant_message=assistant,
            tool_calls=calls,
            request_id=getattr(response, "_request_id", None),
        )

    def user_message(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": text}

    def tool_results(self, outcomes: list[ToolOutcome]) -> list[dict[str, Any]]:
        return [
            {
                "role": "tool",
                "tool_call_id": o.call_id,
                "content": f"ERROR: {o.content}" if o.is_error else o.content,
            }
            for o in outcomes
        ]


def _parse_args(arguments: str) -> dict[str, Any]:
    """Tool arguments arrive as a JSON string; invalid JSON becomes an empty input
    so the tool reports a clear error instead of crashing the loop."""
    try:
        parsed = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}
