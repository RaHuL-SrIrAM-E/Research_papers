"""python -m swarm_delegation {check,mock,run,judge,report}"""

import argparse
import asyncio
import json
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

from .benchmark import MockBenchmark, TerminalBench
from .config import ConfigError, ExperimentConfig, ModelConfig, load_experiment
from .experiment import load_results, run_experiment, write_json
from .judge import judge_run
from .llm import client_factory
from .report import render

PAPER_DIR = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = PAPER_DIR / "reproduction" / "configs" / "experiment.toml"


def apply_overrides(config: ExperimentConfig, args) -> ExperimentConfig:
    """Command-line values that do not change agent behaviour."""
    paths = {}
    if args.tasks_dir:
        paths["tasks_dir"] = str(Path(args.tasks_dir).resolve())
    if args.task_list:
        paths["task_list"] = str(Path(args.task_list).resolve())
    benchmark = replace(config.benchmark, **paths)
    return replace(config, name=args.name or config.name, benchmark=benchmark)


def check(config: ExperimentConfig, args) -> None:
    """Validate configuration and print the plan. Makes no calls."""
    for c in config.conditions:
        print(f"condition {c.name}: n={c.n_agents} O={c.ownership_rule} D={c.fast_dm} "
              f"V={c.completion_voting}")
    print(f"model {config.model.provider}:{config.model.model} "
          f"effort={config.model.reasoning_effort} key from ${config.model.api_key_env}")
    print(f"budget: per run ${config.budget.max_cost_usd_per_run}, "
          f"total ${config.budget.max_cost_usd_total}")
    if config.benchmark.tasks_dir:
        bench = TerminalBench(config, args.config, allow_paid_calls=False)
        n = len(bench.tasks())
        runs = n * len(config.conditions) * config.rounds
        print(f"{n} tasks found; {runs} runs in total")
        if not shutil.which(config.benchmark.harbor_command.split()[0]):
            print("WARNING: harbor command not found")
    else:
        print("benchmark.tasks_dir is not set")


def mock_paper_dir(output: Path) -> Path:
    """Mock results must never sit among real reproduction results."""
    if output.resolve().is_relative_to(PAPER_DIR.parents[1]):
        raise ConfigError("--output for mock runs must be outside the repository")
    output.mkdir(parents=True, exist_ok=True)
    (output / "analysis.md").write_text("Mock runs with scripted agents. Not results.\n")
    return output


def mock(config: ExperimentConfig, args) -> None:
    output = mock_paper_dir(Path(args.output or tempfile.mkdtemp(prefix="swarm-mock-")))
    scripted = ModelConfig(provider="scripted", model="scripted")
    swarm = type(config.swarm)(
        **{**config.swarm.__dict__, "idle_timeout_sec": 0.2, "horizon_sec": 3.0,
           "wall_limit_sec": 30.0, "reference_cost": ""}
    )
    config = type(config)(**{**config.__dict__, "model": scripted, "swarm": swarm, "rounds": 1})
    asyncio.run(run_experiment(config, MockBenchmark(config), output))
    print(render(load_results(output, config.name)))
    print(f"\nMOCK RUN with scripted agents: says nothing about the paper. Records: {output}")


def run(config: ExperimentConfig, args) -> None:
    if config.benchmark.kind != "terminal_bench":
        raise ConfigError("`run` needs benchmark.kind = \"terminal_bench\"; use `mock` otherwise")
    paper_dir = PAPER_DIR
    if config.model.provider == "scripted":
        paper_dir = mock_paper_dir(Path(args.output or tempfile.mkdtemp(prefix="swarm-dry-")))
        print(f"scripted provider: records go to {paper_dir}, not to the paper's results")
    bench = TerminalBench(config, args.config, allow_paid_calls=args.allow_paid_calls)
    asyncio.run(run_experiment(
        config, bench, paper_dir, tasks=args.task, conditions=args.condition,
        rounds=args.rounds, allow_paid_calls=args.allow_paid_calls,
    ))


def judge(config: ExperimentConfig, args) -> None:
    if config.judge.provider != "scripted" and not args.allow_paid_calls:
        raise ConfigError("judging calls a paid API; pass --allow-paid-calls to proceed")
    client = client_factory(config.judge, base_dir=config.base_dir)("judge")

    async def go() -> None:
        spent = 0.0
        for result in load_results(PAPER_DIR, config.name):
            if result["status"] != "completed" or result.get("judged"):
                continue
            if spent >= args.max_cost:
                print(f"stopping: judge budget reached (${spent:.2f})")
                return
            path = Path(result.pop("path"))
            result["judged"] = await judge_run(client, path, config.judge_pricing)
            spent += result["judged"]["judge_cost_usd"]
            write_json(path / "result.json", result)
            print(f"judged {path.name}, total ${spent:.2f}")

    asyncio.run(go())


def report(config: ExperimentConfig, args) -> None:
    paper_dir = Path(args.output) if args.output else PAPER_DIR
    results = load_results(paper_dir, config.name)
    print(json.dumps(results, indent=2) if args.json else render(results))


def build_parser(prog: str, description: str, commands, default_config: Path):
    parser = argparse.ArgumentParser(prog=prog, description=description)
    parser.add_argument("command", choices=list(commands))
    parser.add_argument("--config", type=Path, default=default_config)
    parser.add_argument("--task", action="append", help="repeatable; default: the task list")
    parser.add_argument("--condition", action="append", help="repeatable; default: all")
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--name", help="experiment name; use another one for pilots")
    parser.add_argument("--tasks-dir", help="terminal-bench-2-1/tasks checkout")
    parser.add_argument("--task-list", help="file with one task name per line")
    parser.add_argument("--output", help="record directory for mock and dry runs")
    parser.add_argument("--allow-paid-calls", action="store_true")
    parser.add_argument("--max-cost", type=float, default=20.0, help="judge budget in USD")
    parser.add_argument("--json", action="store_true")
    return parser


def dispatch(parser, commands, argv: list[str] | None) -> int:
    args = parser.parse_args(argv)
    try:
        commands[args.command](apply_overrides(load_experiment(args.config), args), args)
    except (ConfigError, FileNotFoundError) as error:
        print(f"error: {error}")
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    commands = {"check": check, "mock": mock, "run": run, "judge": judge, "report": report}
    parser = build_parser("swarm_delegation", __doc__, commands, DEFAULT_CONFIG)
    return dispatch(parser, commands, argv)
