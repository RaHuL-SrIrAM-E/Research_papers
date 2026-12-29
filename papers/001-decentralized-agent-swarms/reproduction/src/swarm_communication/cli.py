"""python -m swarm_communication {check,mock,run,report}"""

import asyncio
import json
import tempfile
from dataclasses import replace
from pathlib import Path

from swarm_delegation import cli as base
from swarm_delegation.benchmark import MockBenchmark
from swarm_delegation.config import ExperimentConfig, ModelConfig, Pricing
from swarm_delegation.experiment import run_experiment

from .mock import script
from .report import analyse, attach_metrics, render
from .study import channel_label, validate

DEFAULT_CONFIG = base.PAPER_DIR / "reproduction" / "configs" / "communication.toml"


def check(config: ExperimentConfig, args) -> None:
    """Validate the study and print the plan. Makes no calls."""
    validate(config)
    for c in config.conditions:
        print(f"{c.name}: {channel_label(c.channels)}, n={c.n_agents}, {c.workspace} workspaces")
    base.check(config, args)


def mock(config: ExperimentConfig, args) -> None:
    validate(config)
    output = base.mock_paper_dir(Path(args.output or tempfile.mkdtemp(prefix="comms-mock-")))
    swarm = replace(
        config.swarm, idle_timeout_sec=0.3, horizon_sec=8.0, horizon_fraction=None,
        wall_limit_sec=30.0, reference_cost="",
    )
    config = replace(
        config, swarm=swarm, rounds=1, model=ModelConfig(provider="scripted", model="scripted"),
        pricing=Pricing(0.0, 0.0, 0.0),
    )
    asyncio.run(
        run_experiment(
            config, MockBenchmark(config, clients=script), output, conditions=args.condition
        )
    )
    print(render(analyse(config, attach_metrics(output, config.name))))
    print(f"\nMOCK RUN with scripted agents: says nothing about the paper. Records: {output}")


def run(config: ExperimentConfig, args) -> None:
    validate(config)
    if config.model.provider == "scripted" and not args.output:
        args.output = tempfile.mkdtemp(prefix="comms-dry-")
    paper_dir = Path(args.output) if config.model.provider == "scripted" else base.PAPER_DIR
    try:
        base.run(config, args)
    finally:  # also after an interruption
        attach_metrics(paper_dir, config.name)


def report(config: ExperimentConfig, args) -> None:
    paper_dir = Path(args.output) if args.output else base.PAPER_DIR
    analysis = analyse(config, attach_metrics(paper_dir, config.name))
    print(json.dumps(analysis, indent=2) if args.json else render(analysis))


def main(argv: list[str] | None = None) -> int:
    commands = {"check": check, "mock": mock, "run": run, "report": report}
    parser = base.build_parser("swarm_communication", __doc__, commands, DEFAULT_CONFIG)
    return base.dispatch(parser, commands, argv)
