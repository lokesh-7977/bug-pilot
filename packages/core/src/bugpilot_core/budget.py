"""Shared execution budget: every browser, audit, verification and model call draws from it."""
import time
from collections import Counter
from decimal import Decimal

from bugpilot_core.contracts import Budget


class BudgetExceeded(RuntimeError):
    pass


class Meter:
    def __init__(self, budget: Budget):
        self.budget = budget
        self.started = time.monotonic()
        self.tools = 0
        self.tool_counts: Counter[str] = Counter()
        self.model_calls = 0
        self.tokens = 0
        self.cost = Decimal("0")
        self.prior_seconds = 0.0

    @property
    def elapsed(self) -> float:
        return self.prior_seconds + time.monotonic() - self.started

    @property
    def remaining_seconds(self) -> float:
        return max(0.0, self.budget.max_seconds - self.elapsed)

    def snapshot(self) -> dict:
        return {
            "tools": self.tools,
            "tool_counts": dict(self.tool_counts),
            "model_calls": self.model_calls,
            "tokens": self.tokens,
            "cost": str(self.cost),
            "elapsed_seconds": self.elapsed,
        }

    def restore(self, usage: dict) -> None:
        self.tools = usage.get("tools", 0)
        self.tool_counts = Counter(usage.get("tool_counts", {}))
        self.model_calls = usage.get("model_calls", 0)
        self.tokens = usage.get("tokens", 0)
        self.cost = Decimal(str(usage.get("cost", "0")))
        self.prior_seconds = usage.get("elapsed_seconds", 0)

    def reserve_model(self, tokens: int, rate: Decimal) -> Decimal:
        self.check()
        cost = Decimal(tokens) * rate / Decimal(1000000)
        if self.model_calls >= self.budget.max_model_calls:
            raise BudgetExceeded("Model call budget exhausted")
        if self.tokens + tokens > self.budget.max_tokens:
            raise BudgetExceeded("Token reservation exceeds the remaining budget")
        if self.cost + cost > Decimal(str(self.budget.max_cost_usd)):
            raise BudgetExceeded("Cost reservation exceeds the remaining USD budget")
        self.model_calls += 1
        self.tokens += tokens
        self.cost += cost
        return cost

    def spent(self, share: float) -> bool:
        """Is this part of the steps or of the time used up?"""
        return (self.tools >= self.budget.max_tools * share
                or self.elapsed >= self.budget.max_seconds * share)

    def check(self) -> None:
        if self.elapsed >= self.budget.max_seconds:
            raise BudgetExceeded("Runtime budget exhausted")

    def tool(self, name: str = "browser") -> None:
        self.check()
        if self.tools >= self.budget.max_tools:
            raise BudgetExceeded("Tool budget exhausted (includes independent verification)")
        self.tools += 1
        self.tool_counts[name] += 1
