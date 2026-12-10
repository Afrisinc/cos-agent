"""Daily spend cap: price every call, refuse new model calls once today's budget is used."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from cos_agent.core.llm.base import Usage
from cos_agent.storage.models import UsageRecord
from cos_agent.storage.repositories import UsageRepository
from cos_agent.utils.time import local_today


@dataclass(frozen=True, slots=True)
class Price:
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write_multiplier: float = 1.25  # Claude 5-minute cache writes; OpenAI: 0

    @property
    def cache_write(self) -> float:
        return self.input * self.cache_write_multiplier


PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_read=0.10),
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_read=0.01),
}
# Unknown model: assume expensive so the daily cap errs on the safe side.
FALLBACK_PRICE = Price(input=10.00, output=50.00, cache_read=1.00)


class BudgetExceededError(RuntimeError):
    pass


class BudgetService:
    def __init__(
        self,
        repo: UsageRepository,
        daily_limit_usd: float,
        tz: str,
        extra_prices: Mapping[str, Price] | None = None,
    ) -> None:
        self._prices = {**PRICES, **(extra_prices or {})}
        self._repo = repo
        self._limit = daily_limit_usd
        self._tz = tz

    async def spent_today(self) -> float:
        return await self._repo.spent_on(local_today(self._tz))

    async def ensure_available(self) -> None:
        spent = await self.spent_today()
        if spent >= self._limit:
            raise BudgetExceededError(
                f"Daily AI budget reached (${spent:.2f} of ${self._limit:.2f})."
            )

    def price_for(self, model: str) -> Price:
        """Exact id first, then the longest configured id the served model starts with
        (OpenAI responses often name a dated snapshot of the requested model)."""
        if model in self._prices:
            return self._prices[model]
        matches = [k for k in self._prices if model.startswith(k)]
        return self._prices[max(matches, key=len)] if matches else FALLBACK_PRICE

    async def record(self, model: str, usage: Usage, request_id: str | None) -> float:
        price = self.price_for(model)
        inp, out, c_read, c_write = usage.input, usage.output, usage.cache_read, usage.cache_write
        cost = (
            inp * price.input
            + out * price.output
            + c_read * price.cache_read
            + c_write * price.cache_write
        ) / 1_000_000
        await self._repo.add(
            UsageRecord(
                day=local_today(self._tz),
                model=model,
                input_tokens=inp,
                output_tokens=out,
                cache_read_tokens=c_read,
                cache_write_tokens=c_write,
                cost_usd=cost,
                request_id=request_id,
            )
        )
        return cost
