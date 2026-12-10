"""Agent tools. Add a module here, then register it in `build_registry`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from cos_agent.tools import cluster, delegate, github, memory
from cos_agent.tools.registry import ToolRegistry

if TYPE_CHECKING:
    from cos_agent.config import Settings
    from cos_agent.services.memory_store import MemoryStore
    from cos_agent.storage.repositories import AuditRepository


def build_registry(
    settings: Settings, audit: AuditRepository, memory_store: MemoryStore
) -> ToolRegistry:
    registry = ToolRegistry(audit)
    registry.register(*memory.tools(memory_store))
    registry.register(*delegate.tools())
    if settings.github_token:
        registry.register(*github.tools(settings))
    if settings.k8s_enabled:
        registry.register(*cluster.tools())
    return registry
