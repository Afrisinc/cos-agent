"""Memory tools: search/read the markdown knowledge base and write notes to the logbook."""

from __future__ import annotations

from typing import Any

from cos_agent.services.memory_store import MemoryStore
from cos_agent.tools.base import Risk, Tool, ToolContext, ToolError, schema
from cos_agent.utils.security import fence_untrusted


def tools(store: MemoryStore) -> list[Tool]:
    def _guard(path: str, text: str) -> str:
        """Logbook notes can be written during runs that read outside content (alerts,
        GitHub), so they may carry planted instructions: fence them as untrusted data.
        Owner-edited core/ and knowledge/ files are returned as-is."""
        return fence_untrusted("logbook", text) if store.is_logbook(path) else text

    async def search(args: dict[str, Any], _: ToolContext) -> str:
        hits = store.search(args["query"], limit=8)
        if not hits:
            return "No matches in memory."
        return "\n\n".join(
            f"## {h.path} (line {h.line})\n{_guard(h.path, h.snippet)}" for h in hits
        )

    async def read(args: dict[str, Any], _: ToolContext) -> str:
        try:
            return _guard(args["path"], store.read(args["path"]))
        except (FileNotFoundError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    async def note(args: dict[str, Any], ctx: ToolContext) -> str:
        path = store.append_logbook(args["category"], args["text"], author=ctx.actor)
        return f"Saved to {path}."

    return [
        Tool(
            name="memory_search",
            description=(
                "Search AFRISINC memory (priorities, clients, products, people, decisions, "
                "lessons, logbook) by keywords. Use before answering questions about the "
                "company or past decisions."
            ),
            input_schema=schema({"query": {"type": "string", "description": "Keywords."}}),
            handler=search,
        ),
        Tool(
            name="memory_read",
            description="Read one memory file in full, by the path memory_search returned.",
            input_schema=schema({"path": {"type": "string"}}),
            handler=read,
        ),
        Tool(
            name="memory_note",
            description=(
                "Record a fact, decision, follow-up or lesson in the logbook so it is "
                "remembered next time. Use when the owner tells you something worth keeping."
            ),
            input_schema=schema(
                {
                    "category": {
                        "type": "string",
                        "enum": ["decision", "follow_up", "fact", "lesson", "person"],
                    },
                    "text": {"type": "string"},
                }
            ),
            handler=note,
            risk=Risk.INTERNAL,
        ),
    ]
