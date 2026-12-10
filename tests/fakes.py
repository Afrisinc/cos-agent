"""Fake Claude and OpenAI SDK clients: record requests, replay canned responses."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any


class Block(SimpleNamespace):
    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


def claude_msg(stop: str, *content: Block) -> SimpleNamespace:
    return SimpleNamespace(
        model="claude-opus-5-5",
        stop_reason=stop,
        content=list(content),
        usage=SimpleNamespace(
            input_tokens=1000,
            output_tokens=200,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
    )


class FakeClaudeClient:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.requests: list[dict[str, Any]] = []
        self._responses = responses
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **params: Any) -> SimpleNamespace:
        self.requests.append(params)
        return self._responses.pop(0)


def openai_tool_call(call_id: str, name: str, args: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(args)),
    )


def openai_msg(
    finish: str, content: str | None = None, tool_calls: list[Any] | None = None
) -> SimpleNamespace:
    return SimpleNamespace(
        model="test-openai-model-2026-01-01",
        choices=[
            SimpleNamespace(
                finish_reason=finish,
                message=SimpleNamespace(content=content, refusal=None, tool_calls=tool_calls),
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=1000,
            completion_tokens=200,
            prompt_tokens_details=SimpleNamespace(cached_tokens=400),
        ),
    )


class FakeOpenAIClient:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.requests: list[dict[str, Any]] = []
        self._responses = responses
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **params: Any) -> SimpleNamespace:
        self.requests.append(params)
        return self._responses.pop(0)
