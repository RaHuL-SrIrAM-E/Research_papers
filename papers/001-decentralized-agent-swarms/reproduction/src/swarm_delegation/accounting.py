"""Token and cost accounting, and the adjusted-horizon clock (App. B)."""

import bisect
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import Pricing, load_toml
from .llm import Usage


def call_cost(usage: Usage, pricing: Pricing | None) -> float | None:
    if pricing is None:
        return None
    write_price = pricing.cache_write if pricing.cache_write is not None else pricing.input
    plain = max(0, usage.input_tokens - usage.cached_input_tokens - usage.cache_write_tokens)
    return (
        plain * pricing.input
        + usage.cache_write_tokens * write_price
        + usage.cached_input_tokens * pricing.cached_input
        + usage.output_tokens * pricing.output
    ) / 1e6


@dataclass
class Totals:
    calls: int = 0
    retries: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, usage: Usage, cost: float | None, retries: int = 0) -> None:
        self.calls += 1
        self.retries += retries
        for key, value in asdict(usage).items():
            setattr(self, key, getattr(self, key) + value)
        self.cost_usd += cost or 0.0

    def as_dict(self) -> dict:
        return {**asdict(self), "total_tokens": self.input_tokens + self.output_tokens}


class ReferenceCost:
    """C_ref(p, q) in seconds: bilinear interpolation on a grid, with linear
    extrapolation from the edge cells, never below zero (U10).
    """

    def __init__(self, inputs: list[int], outputs: list[int], seconds: list[list[float]]):
        if len(seconds) != len(outputs) or any(len(r) != len(inputs) for r in seconds):
            raise ValueError("seconds must have one row per output length")
        self.inputs, self.outputs, self.seconds = inputs, outputs, seconds

    @classmethod
    def load(cls, path: Path) -> "ReferenceCost":
        data = load_toml(path)
        return cls(data["input_tokens"], data["output_tokens"], data["seconds"])

    @staticmethod
    def _segment(axis: list[int], x: float) -> tuple[int, float]:
        i = min(max(bisect.bisect_right(axis, x) - 1, 0), len(axis) - 2)
        return i, (x - axis[i]) / (axis[i + 1] - axis[i])

    def __call__(self, p: int, q: int) -> float:
        i, x = self._segment(self.inputs, p)
        j, y = self._segment(self.outputs, q)
        low = self.seconds[j][i] * (1 - x) + self.seconds[j][i + 1] * x
        high = self.seconds[j + 1][i] * (1 - x) + self.seconds[j + 1][i + 1] * x
        return max(0.0, low * (1 - y) + high * y)


class AdjustedClock:
    """T_adj = max(0, T_wall - (1/n) * sum(L_i - C_ref(p_i, q_i) - W_i))."""

    def __init__(
        self,
        n_agents: int,
        reference: Callable[[int, int], float] | None,
        now: Callable[[], float] = time.monotonic,
    ):
        self.n_agents, self.reference, self.now = n_agents, reference, now
        self.start = now()
        self.compensation = 0.0

    def wall(self) -> float:
        return self.now() - self.start

    def charge(self, latency: float, usage: Usage, tool_overlap: float = 0.0) -> float:
        if self.reference is None:
            return 0.0
        delta = latency - self.reference(usage.input_tokens, usage.output_tokens) - tool_overlap
        self.compensation += delta
        return delta

    def adjusted(self) -> float:
        return max(0.0, self.wall() - self.compensation / self.n_agents)
