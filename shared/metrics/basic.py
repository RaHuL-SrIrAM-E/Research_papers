from collections.abc import Sequence
from statistics import mean, stdev


def mean_and_std(values: Sequence[float]) -> tuple[float, float | None]:
    """Mean and sample standard deviation; the latter is None for a single value."""
    return mean(values), stdev(values) if len(values) > 1 else None
