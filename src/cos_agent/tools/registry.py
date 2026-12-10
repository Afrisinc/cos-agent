"""Tool registry: lookup, deterministic API listing, audited execution and the approval gate."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from cos_agent.log import get_logger
from cos_agent.tools.base import Tool, ToolContext, ToolError
from cos_agent.utils.security import fence_untrusted
from cos_agent.utils.text import truncate

if TYPE_CHECKING:
    from cos_agent.services.approvals import ApprovalService
    from cos_agent.storage.repositories import AuditRepository

log = get_logger(__name__)

MAX_RESULT_CHARS = 20_000


class ToolResult:
    __slots__ = ("content", "is_error")

    def __init__(self, content: str, is_error: bool = False) -> None:
        self.content = content
        self.is_error = is_error


class ToolRegistry:
    def __init__(self, audit: AuditRepository) -> None:
        self._tools: dict[str, Tool] = {}
        self._audit = audit
        self._approvals: ApprovalService | None = None

    def bind_approvals(self, approvals: ApprovalService) -> None:
        self._approvals = approvals

    def register(self, *tools: Tool) -> None:
        for tool in tools:
            if tool.name in self._tools:
                raise ValueError(f"duplicate tool: {tool.name}")
            self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def to_api(self) -> list[dict[str, Any]]:
        # Sorted so the tools prefix is byte-identical between requests (prompt cache).
        return [self._tools[name].to_api() for name in sorted(self._tools)]

    async def execute(self, name: str, tool_input: dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Run a tool requested by the model. EXTERNAL tools are queued for approval instead."""
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(f"Unknown tool: {name}", is_error=True)

        # Reject bad input up front: the owner is never asked to approve a malformed call.
        if tool.validate is not None:
            try:
                tool.validate(tool_input)
            except ToolError as exc:
                await self._audit.record(
                    actor=ctx.actor,
                    action="tool_call",
                    target=tool.name,
                    status="invalid",
                    input=json.dumps(tool_input, sort_keys=True)[:2000],
                    error=str(exc),
                )
                return ToolResult(f"Error: {exc}", is_error=True)

        if tool.requires_approval:
            if self._approvals is None:
                return ToolResult("Approvals are not configured; action refused.", is_error=True)
            approval = await self._approvals.request(tool, tool_input, ctx)
            return ToolResult(
                f"Queued for the owner's approval (id {approval.id[:8]}). It has NOT been done. "
                "Tell the owner it is waiting for their approval."
            )

        return await self.run_unchecked(tool, tool_input, ctx)

    async def run_unchecked(
        self, tool: Tool, tool_input: dict[str, Any], ctx: ToolContext
    ) -> ToolResult:
        """Run a tool without the approval gate. Only call after approval or for safe tools.
        Validation runs again here, so an approved call is still checked before it executes."""
        try:
            if tool.validate is not None:
                tool.validate(tool_input)
            output = await tool.handler(tool_input, ctx)
            status, is_error = "ok", False
        except ToolError as exc:
            output, status, is_error = f"Error: {exc}", "error", True
        except Exception as exc:
            log.exception("tool crashed", extra={"tool": tool.name})
            output, status, is_error = (
                f"Internal error in {tool.name}: {type(exc).__name__}",
                "error",
                True,
            )

        await self._audit.record(
            actor=ctx.actor,
            action="tool_call",
            target=tool.name,
            status=status,
            input=json.dumps(tool_input, sort_keys=True)[:2000],
            output_preview=output[:500],
        )

        output = truncate(output, MAX_RESULT_CHARS)
        if tool.untrusted_output and not is_error:
            output = fence_untrusted(tool.name, output)
        return ToolResult(output, is_error)
