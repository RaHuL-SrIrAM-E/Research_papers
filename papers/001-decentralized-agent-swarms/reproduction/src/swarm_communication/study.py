"""What makes a configuration a fair channel comparison."""

from swarm_delegation.channels import BOARD, DIRECT, PR
from swarm_delegation.config import ConfigError, ExperimentConfig

PAPER_CHANNEL_SETS = {
    "PR-only": frozenset({PR}),
    "PR + Board": frozenset({PR, BOARD}),
    "Full": frozenset({PR, BOARD, DIRECT}),
}


def channel_label(channels) -> str:
    for label, members in PAPER_CHANNEL_SETS.items():
        if members == frozenset(channels):
            return label
    raise ConfigError(f"{sorted(channels)} is not a configuration the paper evaluated")


def validate(config: ExperimentConfig) -> None:
    """Conditions may differ in channels and swarm size only, with no delegation rule."""
    for c in config.conditions:
        channel_label(c.channels)
        if not c.coordination or c.ownership_rule or c.fast_dm or c.completion_voting:
            raise ConfigError(f"{c.name}: this study runs plain SimSwarm, without rules")
    if len({c.workspace for c in config.conditions}) > 1:
        raise ConfigError("all conditions must use the same workspace mode")
    cells = [(c.n_agents, frozenset(c.channels)) for c in config.conditions]
    if len(cells) != len(set(cells)):
        raise ConfigError("two conditions have the same swarm size and channels")
