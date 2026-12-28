"""Run the condition x task x round matrix, persist results, and resume."""

import hashlib
import json
import os
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

from shared.experiment_tracking import start_run

from . import prompts
from .accounting import Totals
from .benchmark import Benchmark, TrialOutcome
from .config import Condition, ConfigError, ExperimentConfig
from .llm import Usage


def is_paid(config: ExperimentConfig) -> bool:
    return config.model.provider != "scripted"


def fingerprint(config: ExperimentConfig) -> str:
    """Hash of everything that changes agent behaviour. Runs that differ here are not
    comparable, so they may not share an experiment name.
    """
    public = config.public()
    behaviour = {
        "model": public["model"],
        "swarm": public["swarm"],
        "conditions": public["conditions"],
        "agent_timeout_multiplier": config.benchmark.agent_timeout_multiplier,
        "extra_harbor_args": config.benchmark.extra_harbor_args,
        "prompts": prompts.PROMPT_VERSION,
    }
    encoded = json.dumps(behaviour, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()[:12]


def load_results(paper_dir: Path, experiment: str) -> list[dict[str, Any]]:
    results = []
    for path in sorted((paper_dir / "results" / "reproduction").glob("*/result.json")):
        data = json.loads(path.read_text())
        if data.get("experiment") == experiment:
            results.append({**data, "path": str(path.parent)})
    return results


def usage_from_events(run_dir: Path) -> dict[str, Any]:
    """The event log is the source of truth: it survives a killed agent."""
    totals = Totals()
    path = run_dir / "artifacts" / "events.jsonl"
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue  # a line cut short by a crash
            if event["kind"] == "llm_call":
                totals.add(Usage(**event["usage"]), event["cost_usd"], event["retries"])
    return totals.as_dict()


def write_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, default=str))
    os.replace(temporary, path)


def record(
    run_dir: Path, config: ExperimentConfig, condition: Condition, task: str, round_: int,
    run_id: str, outcome: TrialOutcome,
) -> dict[str, Any]:
    agent = outcome.agent
    usage = usage_from_events(run_dir)
    completed = outcome.reward is not None and bool(agent) and "usage" in agent
    failures = list(agent.get("failures", []))
    if outcome.error:
        failures.append(outcome.error)
    if agent.get("stop_reason") in ("all_workers_failed", "setup_failed", "budget_exceeded"):
        completed = False  # not a fair sample of the condition; rerun it
    return {
        "experiment": config.name,
        "settings_fingerprint": fingerprint(config),
        "status": "completed" if completed else "error",
        "run_id": run_id,
        "condition": condition.name,
        "task": task,
        "round": round_,
        "seed": config.seed + round_,
        "n_agents": condition.n_agents,
        "model": {
            "provider": config.model.provider,
            "model": config.model.model,
            "reasoning_effort": config.model.reasoning_effort,
        },
        "usage": usage,
        "estimated_cost_usd": usage["cost_usd"] if config.pricing else None,
        "wall_time_sec": agent.get("wall_time_sec"),
        "adjusted_time_sec": agent.get("adjusted_time_sec"),
        "success": outcome.success,
        "reward": outcome.reward,
        "stop_reason": agent.get("stop_reason"),
        "verification": agent.get("verification", []),
        "duplicate_work": {
            "duplicate_prs_proxy": agent.get("duplicate_prs_proxy"),
            "prs": agent.get("prs"),
            "racing_claims_proxy": agent.get("racing_claims_proxy"),
            "claims": agent.get("claims"),
            "ownership_violations": agent.get("ownership_violations"),
        },
        "merges": {
            "accepted": agent.get("merges"),
            "rejected": agent.get("merge_rejections", []),
        },
        "votes": agent.get("votes"),
        "uncommitted_task_dir_changes": agent.get("uncommitted_task_dir_changes"),
        "failures": failures,
        "prompt_version": agent.get("prompt_version"),
        "metadata": outcome.metadata,
    }


async def run_experiment(
    config: ExperimentConfig,
    benchmark: Benchmark,
    paper_dir: Path,
    *,
    tasks: list[str] | None = None,
    conditions: list[str] | None = None,
    rounds: int | None = None,
    allow_paid_calls: bool = False,
    progress: Callable[[str], None] = print,
) -> list[dict[str, Any]]:
    if is_paid(config):
        if not allow_paid_calls:
            raise ConfigError("this config calls a paid API; pass --allow-paid-calls to proceed")
        if config.pricing is None:
            raise ConfigError("set [pricing], or cost cannot be tracked or capped")
    available = benchmark.tasks()
    tasks = tasks or available
    chosen = [c for c in config.conditions if not conditions or c.name in conditions]
    unknown = (set(tasks) - set(available)) | (
        set(conditions or []) - {c.name for c in config.conditions}
    )
    if unknown:
        raise ConfigError(f"unknown tasks or conditions: {sorted(unknown)}")
    previous = load_results(paper_dir, config.name)
    if {r["settings_fingerprint"] for r in previous} - {fingerprint(config)}:
        raise ConfigError(
            f"experiment {config.name!r} already has runs with different model or swarm "
            "settings; give it a new [experiment] name"
        )
    done = {
        (r["condition"], r["task"], r["round"]) for r in previous if r["status"] == "completed"
    }
    spent = sum(r["usage"]["cost_usd"] for r in previous)
    rng = random.Random(config.seed)
    new = []
    for round_ in range(rounds or config.rounds):
        for task in tasks:
            # shuffled so no condition always runs first
            for condition in rng.sample(chosen, len(chosen)):
                if (condition.name, task, round_) in done:
                    continue
                cap = config.budget.max_cost_usd_per_run
                if config.budget.max_cost_usd_total is not None:
                    left = config.budget.max_cost_usd_total - spent
                    if left <= 0:
                        progress(f"stopping: total budget reached (${spent:.2f})")
                        return new
                    cap = left if cap is None else min(cap, left)
                run = start_run(
                    paper_dir, track="reproduction", seed=config.seed + round_,
                    config={**config.public(), "condition": condition.name, "task": task,
                            "round": round_},
                )
                try:
                    outcome = await benchmark.run_trial(task, condition, run.path, cap)
                except Exception as error:
                    outcome = TrialOutcome(None, error=f"{type(error).__name__}: {error}")
                result = record(run.path, config, condition, task, round_, run.id, outcome)
                write_json(run.path / "result.json", result)
                metrics = {
                    k: result["usage"][k] for k in ("input_tokens", "output_tokens", "cost_usd")
                }
                if outcome.reward is not None:
                    metrics["reward"] = outcome.reward
                run.log_metrics(metrics)
                spent += result["usage"]["cost_usd"]
                new.append(result)
                progress(
                    f"{condition.name} {task} round {round_}: {result['status']} "
                    f"reward={outcome.reward} stop={result['stop_reason']} total=${spent:.2f}"
                )
    return new
