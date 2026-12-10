"""Channel-agnostic interface for reaching the owner."""

from __future__ import annotations

from typing import Protocol

from cos_agent.storage.models import ApprovalRequest


class Notifier(Protocol):
    async def send_text(self, text: str) -> None:
        """Send a message to the owner."""

    async def send_approval(self, approval: ApprovalRequest) -> None:
        """Ask the owner to approve or reject an action."""


class ConsoleNotifier:
    """Prints instead of sending. Used for local runs without Telegram configured."""

    async def send_text(self, text: str) -> None:
        print(f"\n[to owner]\n{text}\n")

    async def send_approval(self, approval: ApprovalRequest) -> None:
        print(
            f"\n[approval needed] {approval.summary}\n"
            f"  approve: cos-agent approve {approval.id}\n"
            f"  reject:  cos-agent reject {approval.id}\n"
        )
