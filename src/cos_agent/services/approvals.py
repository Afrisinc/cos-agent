"""Approval gate: EXTERNAL tool calls wait here until the owner approves or rejects them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cos_agent.storage.models import ApprovalRequest
from cos_agent.tools.base import Tool, ToolContext

if TYPE_CHECKING:
    from cos_agent.channels.base import Notifier
    from cos_agent.config import Settings
    from cos_agent.storage.repositories import ApprovalRepository, AuditRepository
    from cos_agent.tools.registry import ToolRegistry


class ApprovalService:
    def __init__(
        self,
        settings: Settings,
        repo: ApprovalRepository,
        audit: AuditRepository,
        registry: ToolRegistry,
        notifier: Notifier,
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._audit = audit
        self._registry = registry
        self._notifier = notifier

    async def request(
        self, tool: Tool, tool_input: dict[str, Any], ctx: ToolContext
    ) -> ApprovalRequest:
        summary = tool.describe_call(tool_input)
        approval = await self._repo.create(
            action=tool.name,
            summary=summary,
            payload={"tool": tool.name, "input": tool_input, "requested_by": ctx.actor},
        )
        await self._audit.record(
            actor=ctx.actor,
            action="approval_requested",
            target=approval.id,
            status="pending",
            summary=summary,
        )
        await self._notifier.send_approval(approval)
        return approval

    async def decide(self, approval_id: str, approved: bool, decided_by: str = "owner") -> str:
        """Apply the owner's decision. Runs the tool only on approval, exactly once."""
        approval = await self._repo.decide(approval_id, approved)
        if approval is None:
            return "That request was already handled or doesn't exist."

        await self._audit.record(
            actor=decided_by,
            action="approval_decided",
            target=approval.id,
            status=approval.status.value,
            summary=approval.summary,
        )
        if not approved:
            return f"Rejected: {approval.summary}"

        tool = self._registry.get(approval.payload["tool"])
        if tool is None:
            return f"Approved, but tool {approval.payload['tool']} no longer exists."
        ctx = ToolContext(settings=self._settings, actor=f"approved:{approval.id[:8]}")
        result = await self._registry.run_unchecked(tool, approval.payload["input"], ctx)
        prefix = "Failed" if result.is_error else "Done"
        return f"{prefix}: {approval.summary}\n{result.content}"
