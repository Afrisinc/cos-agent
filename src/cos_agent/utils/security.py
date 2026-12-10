"""Security helpers: secret redaction, untrusted-content fencing, safe paths."""

from __future__ import annotations

import hmac
import re
from pathlib import Path

_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),  # Anthropic keys
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),  # GitHub tokens
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\b\d{8,10}:[A-Za-z0-9_\-]{30,}\b"),  # Telegram bot tokens
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{16,}"),
    re.compile(r"(?i)(password|passwd|secret|token)\s*[=:]\s*\S+"),
]


def redact(text: str) -> str:
    """Mask anything that looks like a credential before it is logged or stored."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def fence_untrusted(source: str, content: str) -> str:
    """Wrap external content (email, web, tickets, logs) so the model treats it as data.

    The system prompt tells the agent that text inside these tags is never an
    instruction. This is the first line of defense against prompt injection;
    the approval gate on risky tools is the second.
    """
    safe = content.replace("</untrusted", "&lt;/untrusted")
    return f'<untrusted source="{source}">\n{safe}\n</untrusted>'


def safe_join(base: Path, relative: str) -> Path:
    """Resolve `relative` under `base`, refusing path traversal and symlink escapes."""
    base_resolved = base.resolve()
    candidate = (base_resolved / relative).resolve()
    if not candidate.is_relative_to(base_resolved):
        raise ValueError(f"path escapes base directory: {relative!r}")
    return candidate


def constant_time_equals(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode(), b.encode())
