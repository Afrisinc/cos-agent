"""Chief of Staff agent: a provider-neutral tool-use loop with budget, audit and approvals.

Why a manual loop (not an SDK tool runner): we need to stop on budget, route EXTERNAL
tools to the approval queue, and record every call. History is append-only: a session is
never trimmed or edited, it is replaced by a fresh one when long (see SessionRepository).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from cos_agent.config import Settings
from cos_agent.core.llm import (
    LLMConnectionError,
    LLMError,
    LLMProvider,
    LLMRateLimitError,
    StopReason,
    ToolOutcome,
)
from cos_agent.core.prompts import JOB_CONTRACT, build_system_prompt
from cos_agent.log import get_logger
from cos_agent.services.budget import BudgetExceededError, BudgetService
from cos_agent.services.memory_store import MemoryStore
from cos_agent.tools.base import ToolContext
from cos_agent.tools.registry import ToolRegistry
from cos_agent.utils.time import human_datetime

log = get_logger(__name__)

NO_ACTION = "NO_ACTION"


@dataclass(slots=True)
class RunResult:
    text: str
    messages: list[dict[str, Any]]  # full history to persist (append-only, provider-native)
    provider: str = ""
    cost_usd: float = 0.0
    tool_calls: list[str] = field(default_factory=list)
    completed: bool = True  # False => don't persist this turn

    @property
    def is_silent(self) -> bool:
        return self.text.strip() == NO_ACTION


class ChiefOfStaff:
    def __init__(
        self,
        settings: Settings,
        llm: LLMProvider,
        registry: ToolRegistry,
        memory: MemoryStore,
        budget: BudgetService,
    ) -> None:
        self._settings = settings
        self._llm = llm
        self._registry = registry
        self._memory = memory
        self._budget = budget

    @property
    def provider(self) -> str:
        return self._llm.name

    def _system(self, job: bool) -> str:
        text = build_system_prompt(self._memory.core_context())
        return f"{text}\n\n{JOB_CONTRACT}" if job else text

    async def run(
        self,
        user_text: str,
        *,
        history: list[dict[str, Any]] | None = None,
        actor: str = "owner",
        job: bool = False,
    ) -> RunResult:
        llm = self._llm
        messages: list[dict[str, Any]] = list(history or [])
        messages.append(
            llm.user_message(f"[Now: {human_datetime(self._settings.timezone)}]\n{user_text}")
        )
        ctx = ToolContext(settings=self._settings, actor=actor)
        system = self._system(job)
        tools = self._registry.to_api()
        result = RunResult(text="", messages=messages, provider=llm.name)

        for _ in range(self._settings.max_tool_iterations):
            try:
                await self._budget.ensure_available()
            except BudgetExceededError as exc:
                return _abort(
                    result, f"{exc} I'll be back tomorrow, or raise COS_DAILY_BUDGET_USD."
                )

            try:
                response = await llm.complete(system, tools, messages)
            except LLMRateLimitError:
                return _abort(
                    result, f"{llm.label} is rate-limiting me right now. Try again in a minute."
                )
            except LLMConnectionError:
                return _abort(result, f"I can't reach the {llm.label} API. Try again shortly.")
            except LLMError as exc:
                log.error("llm api error", extra={"provider": llm.name, "status": exc.status})
                return _abort(
                    result, f"{llm.label} API error ({exc.status}). Logged; try again shortly."
                )

            result.cost_usd += await self._budget.record(
                response.model, response.usage, response.request_id
            )
            messages.append(response.assistant_message)

            if response.stop is StopReason.REFUSAL:
                return _abort(result, "I can't help with that request.")
            if response.stop is StopReason.PAUSE:
                continue
            if response.stop is not StopReason.TOOL_USE or not response.tool_calls:
                result.text = response.text
                if response.stop is StopReason.MAX_TOKENS:
                    result.text += "\n\n(Reply cut short: ask me to continue.)"
                return result

            calls = response.tool_calls
            outcomes = await asyncio.gather(
                *(self._registry.execute(c.name, c.input, ctx) for c in calls)
            )
            result.tool_calls.extend(c.name for c in calls)
            messages.extend(
                llm.tool_results(
                    [
                        ToolOutcome(c.id, o.content, o.is_error)
                        for c, o in zip(calls, outcomes, strict=True)
                    ]
                )
            )

        return _abort(result, "I hit my step limit on this one. Try a narrower request.")


def _abort(result: RunResult, message: str) -> RunResult:
    result.text = message
    result.completed = False
    return result
