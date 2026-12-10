"""Repositories: the only place that issues queries. Keeps SQL out of business logic."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update

from cos_agent.storage.db import Database
from cos_agent.storage.models import (
    ApprovalRequest,
    ApprovalStatus,
    AuditEvent,
    ConversationSession,
    UsageRecord,
)
from cos_agent.utils.security import redact
from cos_agent.utils.time import utcnow


class SessionRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def get_active(
        self, channel: str, chat_id: str, provider: str, max_turns: int, idle_hours: int
    ) -> ConversationSession:
        """Return the active session, starting a fresh one if the old one is long, idle,
        or was written by a different model provider (formats are not interchangeable)."""
        async with self._db.session() as s:
            current = await s.scalar(
                select(ConversationSession).where(
                    ConversationSession.channel == channel,
                    ConversationSession.chat_id == chat_id,
                    ConversationSession.active.is_(True),
                )
            )
            stale = current is not None and (
                current.turns >= max_turns
                or current.provider != provider
                or utcnow() - _aware(current.updated_at) > timedelta(hours=idle_hours)
            )
            if current is not None and not stale:
                return current
            if current is not None:
                current.active = False
            fresh = ConversationSession(
                channel=channel, chat_id=chat_id, provider=provider, messages=[]
            )
            s.add(fresh)
            return fresh

    async def save_turn(self, session_id: str, messages: list[Any]) -> None:
        async with self._db.session() as s:
            await s.execute(
                update(ConversationSession)
                .where(ConversationSession.id == session_id)
                .values(
                    messages=messages,
                    turns=ConversationSession.turns + 1,
                    updated_at=utcnow(),
                )
            )

    async def reset(self, channel: str, chat_id: str) -> None:
        async with self._db.session() as s:
            await s.execute(
                update(ConversationSession)
                .where(
                    ConversationSession.channel == channel,
                    ConversationSession.chat_id == chat_id,
                )
                .values(active=False)
            )


class AuditRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def record(
        self, actor: str, action: str, target: str, status: str, **detail: Any
    ) -> None:
        clean = {k: redact(v) if isinstance(v, str) else v for k, v in detail.items()}
        async with self._db.session() as s:
            s.add(
                AuditEvent(actor=actor, action=action, target=target, status=status, detail=clean)
            )


class ApprovalRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def create(self, action: str, summary: str, payload: dict[str, Any]) -> ApprovalRequest:
        async with self._db.session() as s:
            req = ApprovalRequest(action=action, summary=summary, payload=payload)
            s.add(req)
            await s.flush()
            return req

    async def decide(self, approval_id: str, approved: bool) -> ApprovalRequest | None:
        """Atomically move a PENDING request to APPROVED/REJECTED. Returns None if not pending."""
        new_status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        async with self._db.session() as s:
            result = await s.execute(
                update(ApprovalRequest)
                .where(
                    ApprovalRequest.id == approval_id,
                    ApprovalRequest.status == ApprovalStatus.PENDING,
                )
                .values(status=new_status, decided_at=utcnow())
            )
            if result.rowcount == 0:  # type: ignore[attr-defined]
                return None
            return await s.get(ApprovalRequest, approval_id)

    async def list_pending(self) -> list[ApprovalRequest]:
        async with self._db.session() as s:
            rows = await s.scalars(
                select(ApprovalRequest)
                .where(ApprovalRequest.status == ApprovalStatus.PENDING)
                .order_by(ApprovalRequest.created_at)
            )
            return list(rows)


class UsageRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def add(self, record: UsageRecord) -> None:
        async with self._db.session() as s:
            s.add(record)

    async def spent_on(self, day: date) -> float:
        async with self._db.session() as s:
            total = await s.scalar(
                select(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).where(
                    UsageRecord.day == day
                )
            )
            return float(total or 0.0)


def _aware(dt: datetime) -> datetime:
    """SQLite drops tzinfo; treat naive timestamps as UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
