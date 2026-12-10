from __future__ import annotations

import pytest

from cos_agent.services.memory_store import MemoryStore


def test_core_context_loads_core_only(memory: MemoryStore) -> None:
    core = memory.core_context()
    assert "RICTA" in core
    assert "SchoolPay" not in core


def test_search_finds_knowledge(memory: MemoryStore) -> None:
    hits = memory.search("who owns schoolpay")
    assert hits and hits[0].path == "knowledge/products.md"


def test_logbook_roundtrip(memory: MemoryStore) -> None:
    rel = memory.append_logbook("decision", "Use Postgres 16 for SchoolPay", author="owner")
    assert rel.startswith("logbook/")
    assert "Postgres 16" in memory.read(rel)
    assert any(h.path == rel for h in memory.search("postgres schoolpay"))


def test_separate_logbook_dir(tmp_path, memory: MemoryStore) -> None:  # type: ignore[no-untyped-def]
    store = MemoryStore(memory.root, logbook_dir=tmp_path / "pvc")
    rel = store.append_logbook("fact", "Leave starts 4 January", author="owner")
    assert (tmp_path / "pvc").glob("*.md")
    assert "Leave starts" in store.read(rel)


def test_read_rejects_traversal(memory: MemoryStore) -> None:
    with pytest.raises(ValueError):
        memory.read("../../etc/passwd")
