"""Markdown memory (GBrain-style): plain files in Git, human-readable and reviewable.

Layout (see memory/README.md):
  core/        loaded into the system prompt on every run (keep it short)
  knowledge/   clients, products, people; searched on demand
  logbook/     append-only notes the agent writes, one file per month

In Kubernetes, core/ and knowledge/ come read-only from Git (git-sync) while the logbook
lives on a persistent volume, so `logbook_dir` can point somewhere else.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from cos_agent.utils.security import safe_join
from cos_agent.utils.time import utcnow

CORE_DIR = "core"
LOGBOOK_DIR = "logbook"
MAX_CORE_CHARS = 12_000


@dataclass(frozen=True, slots=True)
class SearchHit:
    path: str
    line: int
    snippet: str
    score: int


class MemoryStore:
    def __init__(self, root: Path, logbook_dir: Path | None = None) -> None:
        self.root = root
        self.logbook_dir = logbook_dir or root / LOGBOOK_DIR
        self.logbook_dir.mkdir(parents=True, exist_ok=True)

    def _resolve(self, relative: str) -> Path:
        """Map a memory path (as returned by search) to a file on disk."""
        prefix = f"{LOGBOOK_DIR}/"
        if relative.startswith(prefix):
            return safe_join(self.logbook_dir, relative.removeprefix(prefix))
        return safe_join(self.root, relative)

    def is_logbook(self, relative: str) -> bool:
        """True if `relative` resolves to a file inside the logbook, however it is spelled
        (e.g. 'core/../logbook/2026-12.md')."""
        try:
            path = self._resolve(relative)
        except ValueError:
            return False
        return path.is_relative_to(self.logbook_dir.resolve())

    def _files(self) -> list[tuple[str, Path]]:
        """(display path, file) for every memory file, logbook included exactly once."""
        files: dict[str, Path] = {}
        for p in self.root.rglob("*.md"):
            files[str(p.relative_to(self.root))] = p
        for p in self.logbook_dir.glob("*.md"):
            files[f"{LOGBOOK_DIR}/{p.name}"] = p
        return sorted(files.items())

    def core_context(self) -> str:
        """Concatenate core/*.md in a stable order (stable = cacheable system prompt)."""
        core = self.root / CORE_DIR
        if not core.is_dir():
            return ""
        parts = [
            f"### {p.relative_to(self.root)}\n{p.read_text(encoding='utf-8').strip()}"
            for p in sorted(core.glob("*.md"))
        ]
        text = "\n\n".join(parts)
        return text[:MAX_CORE_CHARS]

    def read(self, relative: str) -> str:
        path = self._resolve(relative)
        if path.suffix != ".md" or not path.is_file():
            raise FileNotFoundError(f"no memory file at {relative}")
        return path.read_text(encoding="utf-8")

    def search(self, query: str, limit: int = 8) -> list[SearchHit]:
        """Keyword search scored by how many query terms appear near each line.

        Good enough for a few hundred files. Swap for Postgres full-text or pgvector
        (behind this same method) when memory grows.
        """
        terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 2]
        if not terms:
            return []
        hits: list[SearchHit] = []
        for display, path in self._files():
            lines = path.read_text(encoding="utf-8").splitlines()
            for i, line in enumerate(lines):
                window = " ".join(lines[max(0, i - 1) : i + 2]).lower()
                score = sum(window.count(t) for t in terms)
                if score and any(t in line.lower() for t in terms):
                    snippet = "\n".join(lines[max(0, i - 2) : i + 4])
                    hits.append(SearchHit(display, i + 1, snippet, score))
        # Best score first; newer logbook months win ties.
        hits.sort(key=lambda h: (h.score, h.path), reverse=True)
        return _dedupe(hits)[:limit]

    def append_logbook(self, category: str, text: str, author: str) -> str:
        now = utcnow()
        rel = f"{LOGBOOK_DIR}/{now:%Y-%m}.md"
        path = self._resolve(rel)
        entry = f"- {now:%Y-%m-%d %H:%M}Z [{category}] ({author}) {text.strip()}\n"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(entry)
        return rel


def _dedupe(hits: list[SearchHit]) -> list[SearchHit]:
    """Drop hits within 3 lines of a better hit in the same file."""
    kept: list[SearchHit] = []
    for hit in hits:
        if not any(k.path == hit.path and abs(k.line - hit.line) <= 3 for k in kept):
            kept.append(hit)
    return kept
