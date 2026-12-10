from __future__ import annotations

import os
from pathlib import Path

import pytest

from cos_agent.config import Settings
from cos_agent.services.memory_store import MemoryStore
from cos_agent.storage.db import Database
from cos_agent.storage.models import Base
from cos_agent.storage.repositories import AuditRepository

# CI sets this to a real Postgres; locally each test gets a throwaway SQLite file.
TEST_DATABASE_URL = os.environ.get("COS_TEST_DATABASE_URL")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=TEST_DATABASE_URL or f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        memory_dir=tmp_path / "memory",
        daily_budget_usd=1.0,
    )


@pytest.fixture
async def db(settings: Settings) -> Database:
    database = Database(settings.database_url)
    if TEST_DATABASE_URL:  # shared server: start every test from empty tables
        async with database.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
    await database.create_schema()
    yield database  # type: ignore[misc]
    await database.dispose()


@pytest.fixture
def audit(db: Database) -> AuditRepository:
    return AuditRepository(db)


@pytest.fixture
def memory(settings: Settings) -> MemoryStore:
    root = settings.memory_dir
    (root / "core").mkdir(parents=True)
    (root / "knowledge").mkdir()
    (root / "core" / "01-priorities.md").write_text("# Priorities\n1. RICTA tender due Friday\n")
    (root / "knowledge" / "products.md").write_text(
        "# Products\n\n## SchoolPay\n- Runs in namespace schoolpay\n- Owner: Jean\n"
    )
    return MemoryStore(root)
