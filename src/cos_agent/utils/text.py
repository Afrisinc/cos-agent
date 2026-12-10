"""Text helpers: truncation and chunking for chat channels."""

from __future__ import annotations

TELEGRAM_MAX_CHARS = 4096


def truncate(text: str, limit: int, marker: str = "\n…[truncated]") -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - len(marker))] + marker


def chunk(text: str, size: int = TELEGRAM_MAX_CHARS) -> list[str]:
    """Split text into chunks <= size, preferring paragraph then line boundaries."""
    if len(text) <= size:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > size:
        cut = remaining.rfind("\n\n", 0, size)
        if cut <= 0:
            cut = remaining.rfind("\n", 0, size)
        if cut <= 0:
            cut = size
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks
