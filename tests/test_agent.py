"""Agent loop tests against fake Claude and OpenAI clients (no network, no API key)."""

from __future__ import annotations

from cos_agent.config import Settings
from cos_agent.core.agent import ChiefOfStaff
from cos_agent.core.llm.base import LLMProvider
from cos_agent.core.llm.claude import ClaudeProvider
from cos_agent.core.llm.openai_chat import OpenAIProvider
from cos_agent.services.budget import BudgetService, Price
from cos_agent.services.memory_store import MemoryStore
from cos_agent.storage.db import Database
from cos_agent.storage.repositories import AuditRepository, UsageRepository
from cos_agent.tools import memory as memory_tools
from cos_agent.tools.registry import ToolRegistry
from tests.fakes import (
    Block,
    FakeClaudeClient,
    FakeOpenAIClient,
    claude_msg,
    openai_msg,
    openai_tool_call,
)


def _claude(client: FakeClaudeClient) -> ClaudeProvider:
    return ClaudeProvider(client, "claude-opus-5-5", "medium", 16000, refusal_fallback=True)  # type: ignore[arg-type]


def _openai(client: FakeOpenAIClient) -> OpenAIProvider:
    return OpenAIProvider(client, "test-openai-model", 16000, reasoning_effort=None)


def _agent(settings: Settings, db: Database, memory: MemoryStore, llm: LLMProvider) -> ChiefOfStaff:
    registry = ToolRegistry(AuditRepository(db))
    registry.register(*memory_tools.tools(memory))
    budget = BudgetService(
        UsageRepository(db),
        settings.daily_budget_usd,
        settings.timezone,
        extra_prices={"test-openai-model": Price(1.0, 4.0, 0.25, cache_write_multiplier=0)},
    )
    return ChiefOfStaff(settings, llm, registry, memory, budget)


# ---- Claude --------------------------------------------------------------------------


async def test_claude_tool_loop(settings: Settings, db: Database, memory: MemoryStore) -> None:
    client = FakeClaudeClient(
        [
            claude_msg(
                "tool_use",
                Block(type="tool_use", id="t1", name="memory_search", input={"query": "schoolpay"}),
            ),
            claude_msg("end_turn", Block(type="text", text="Jean owns SchoolPay.")),
        ]
    )
    result = await _agent(settings, db, memory, _claude(client)).run("Who owns SchoolPay?")

    assert result.text == "Jean owns SchoolPay." and result.completed
    assert result.provider == "claude" and result.tool_calls == ["memory_search"]
    tool_result = result.messages[2]["content"][0]
    assert tool_result["tool_use_id"] == "t1" and "Jean" in tool_result["content"]
    first, second = client.requests
    # Prompt-cache friendly: identical system + tools on every request.
    assert first["system"] == second["system"] and first["tools"] == second["tools"]
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert all(t["strict"] for t in first["tools"])
    assert first["fallbacks"] == "default"
    assert "RICTA" in first["system"][0]["text"]
    assert result.cost_usd > 0


async def test_claude_refusal_is_not_persisted(
    settings: Settings, db: Database, memory: MemoryStore
) -> None:
    client = FakeClaudeClient([claude_msg("refusal")])
    result = await _agent(settings, db, memory, _claude(client)).run("something")
    assert not result.completed


# ---- OpenAI --------------------------------------------------------------------------


async def test_openai_tool_loop(settings: Settings, db: Database, memory: MemoryStore) -> None:
    client = FakeOpenAIClient(
        [
            openai_msg(
                "tool_calls",
                tool_calls=[openai_tool_call("c1", "memory_search", {"query": "schoolpay"})],
            ),
            openai_msg("stop", content="Jean owns SchoolPay."),
        ]
    )
    result = await _agent(settings, db, memory, _openai(client)).run("Who owns SchoolPay?")

    assert result.text == "Jean owns SchoolPay." and result.completed
    assert result.provider == "openai" and result.tool_calls == ["memory_search"]
    # History in OpenAI format: user, assistant(tool_calls), tool, assistant
    roles = [m["role"] for m in result.messages]
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert result.messages[1]["tool_calls"][0]["id"] == "c1"
    assert result.messages[2]["tool_call_id"] == "c1"
    assert "Jean" in result.messages[2]["content"]

    system = client.requests[0]["messages"][0]
    assert system["role"] == "system" and "RICTA" in system["content"]
    fn = client.requests[0]["tools"][0]["function"]
    assert fn["strict"] is True and fn["parameters"]["additionalProperties"] is False
    # Dated snapshot priced by prefix: 600 uncached in, 400 cached, 200 out (x2 calls).
    expected = 2 * (600 * 1.0 + 400 * 0.25 + 200 * 4.0) / 1_000_000
    assert abs(result.cost_usd - expected) < 1e-9


async def test_openai_bad_tool_json_reports_error(
    settings: Settings, db: Database, memory: MemoryStore
) -> None:
    bad = openai_tool_call("c1", "memory_read", {})
    bad.function.arguments = "{not json"
    client = FakeOpenAIClient(
        [openai_msg("tool_calls", tool_calls=[bad]), openai_msg("stop", content="Sorry.")]
    )
    result = await _agent(settings, db, memory, _openai(client)).run("read it")
    assert result.completed and result.messages[2]["content"].startswith("ERROR:")


async def test_openai_content_filter_is_refusal(
    settings: Settings, db: Database, memory: MemoryStore
) -> None:
    client = FakeOpenAIClient([openai_msg("content_filter")])
    result = await _agent(settings, db, memory, _openai(client)).run("x")
    assert not result.completed


# ---- Shared --------------------------------------------------------------------------


async def test_budget_stops_the_loop(settings: Settings, db: Database, memory: MemoryStore) -> None:
    settings = settings.model_copy(update={"daily_budget_usd": 0.0})
    client = FakeClaudeClient([])
    result = await _agent(settings, db, memory, _claude(client)).run("hi")
    assert not result.completed and "budget" in result.text.lower()
    assert client.requests == []


async def test_history_is_append_only(
    settings: Settings, db: Database, memory: MemoryStore
) -> None:
    history = [
        {"role": "user", "content": "earlier"},
        {"role": "assistant", "content": [{"type": "text", "text": "ok"}]},
    ]
    snapshot = [dict(m) for m in history]
    client = FakeClaudeClient([claude_msg("end_turn", Block(type="text", text="hello"))])
    result = await _agent(settings, db, memory, _claude(client)).run("next", history=history)
    assert result.messages[:2] == snapshot and history == snapshot
