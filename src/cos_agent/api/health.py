"""Liveness / readiness probes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from cos_agent.api.deps import ContainerDep

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readiness(container: ContainerDep) -> dict[str, Any]:
    try:
        async with container.db.session() as s:
            await s.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(503, "database unavailable") from exc
    return {"status": "ready", "spent_today_usd": round(await container.budget.spent_today(), 4)}
