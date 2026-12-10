"""Composition root: builds every service once and wires dependencies.

Both the web app (FastAPI lifespan) and the CLI jobs use this, so there is exactly one
place that decides how the agent is assembled.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from cos_agent.channels.base import ConsoleNotifier, Notifier
from cos_agent.channels.speech import Transcriber
from cos_agent.channels.telegram import TelegramClient, TelegramNotifier
from cos_agent.config import Settings
from cos_agent.core.agent import ChiefOfStaff, RunResult
from cos_agent.core.llm import build_provider
from cos_agent.log import get_logger
from cos_agent.services.approvals import ApprovalService
from cos_agent.services.budget import BudgetService, Price
from cos_agent.services.memory_store import MemoryStore
from cos_agent.storage.db import Database
from cos_agent.storage.repositories import (
    ApprovalRepository,
    AuditRepository,
    SessionRepository,
    UsageRepository,
)
from cos_agent.tools import build_registry
from cos_agent.tools.registry import ToolRegistry

log = get_logger(__name__)


@dataclass(slots=True)
class Container:
    settings: Settings
    db: Database
    sessions: SessionRepository
    audit: AuditRepository
    approvals_repo: ApprovalRepository
    memory: MemoryStore
    budget: BudgetService
    registry: ToolRegistry
    approvals: ApprovalService
    agent: ChiefOfStaff
    notifier: Notifier
    telegram: TelegramClient | None
    transcriber: Transcriber | None
    # One conversation turn at a time per chat, so history stays append-only.
    _chat_locks: dict[str, asyncio.Lock] = field(default_factory=dict)

    @classmethod
    async def build(cls, settings: Settings) -> Container:
        db = Database(settings.database_url)
        await db.create_schema()

        audit = AuditRepository(db)
        memory = MemoryStore(settings.memory_dir, settings.logbook_dir)
        llm = build_provider(settings)
        budget = BudgetService(
            UsageRepository(db),
            settings.daily_budget_usd,
            settings.timezone,
            extra_prices=_openai_prices(settings),
        )
        registry = build_registry(settings, audit, memory)

        telegram: TelegramClient | None = None
        notifier: Notifier
        if settings.telegram_bot_token and settings.telegram_owner_chat_id:
            telegram = TelegramClient(settings.telegram_bot_token.get_secret_value())
            notifier = TelegramNotifier(telegram, settings.telegram_owner_chat_id)
        else:
            notifier = ConsoleNotifier()

        approvals_repo = ApprovalRepository(db)
        approvals = ApprovalService(settings, approvals_repo, audit, registry, notifier)
        registry.bind_approvals(approvals)

        agent = ChiefOfStaff(settings, llm, registry, memory, budget)

        transcriber = (
            Transcriber(settings.stt_url, settings.stt_model) if settings.stt_url else None
        )

        return cls(
            settings=settings,
            db=db,
            sessions=SessionRepository(db),
            audit=audit,
            approvals_repo=approvals_repo,
            memory=memory,
            budget=budget,
            registry=registry,
            approvals=approvals,
            agent=agent,
            notifier=notifier,
            telegram=telegram,
            transcriber=transcriber,
        )

    async def close(self) -> None:
        if self.telegram:
            await self.telegram.close()
        await self.db.dispose()

    # ---- High-level use cases -------------------------------------------------------

    async def chat(self, channel: str, chat_id: str, text: str) -> RunResult:
        """One owner message in a persistent conversation."""
        lock = self._chat_locks.setdefault(f"{channel}:{chat_id}", asyncio.Lock())
        async with lock:
            return await self._chat_locked(channel, chat_id, text)

    async def _chat_locked(self, channel: str, chat_id: str, text: str) -> RunResult:
        session = await self.sessions.get_active(
            channel,
            chat_id,
            self.agent.provider,
            self.settings.session_max_turns,
            self.settings.session_idle_hours,
        )
        result = await self.agent.run(text, history=session.messages, actor="owner")
        if result.completed:
            await self.sessions.save_turn(session.id, result.messages)
        await self.audit.record(
            actor="cos",
            action="message_out",
            target=f"{channel}:{chat_id}",
            status="ok",
            cost_usd=round(result.cost_usd, 5),
            tools=",".join(result.tool_calls),
        )
        return result

    async def run_job(self, name: str, prompt: str, notify: bool = True) -> RunResult:
        """A one-shot, stateless run (schedules, alerts). Silent if the agent says NO_ACTION."""
        result = await self.agent.run(prompt, actor=f"job:{name}", job=True)
        sent = notify and not result.is_silent
        if sent:
            await self.notifier.send_text(result.text)
        await self.audit.record(
            actor=f"job:{name}",
            action="job_run",
            target=name,
            status="sent" if sent else "silent",
            cost_usd=round(result.cost_usd, 5),
        )
        return result


def summary(container: Container) -> dict[str, Any]:
    """Non-secret runtime facts for /health and startup logs."""
    s = container.settings
    openai = container.agent.provider == "openai"
    return {
        "provider": container.agent.provider,
        "model": s.openai_model if openai else s.model,
        "effort": s.openai_reasoning_effort if openai else s.effort,
        "tools": sorted(t["name"] for t in container.registry.to_api()),
        "telegram": container.telegram is not None,
        "voice": container.transcriber is not None,
    }


def _openai_prices(settings: Settings) -> dict[str, Price]:
    """Budget prices for the configured OpenAI model, from COS_OPENAI_PRICE_* settings."""
    if not settings.openai_model:
        return {}
    if settings.openai_price_input is None or settings.openai_price_output is None:
        log.warning(
            "COS_OPENAI_PRICE_INPUT/OUTPUT not set; OpenAI calls are priced high to protect "
            "the daily budget",
            extra={"model": settings.openai_model},
        )
        return {}
    return {
        settings.openai_model: Price(
            input=settings.openai_price_input,
            output=settings.openai_price_output,
            cache_read=settings.openai_price_cached or settings.openai_price_input,
            cache_write_multiplier=0.0,
        )
    }
