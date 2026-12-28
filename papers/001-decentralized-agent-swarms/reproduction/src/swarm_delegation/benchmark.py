"""Benchmark adapters: Terminal-Bench 2.1 through Harbor, and a local mock."""

import asyncio
import json
import os
import shlex
import tempfile
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .accounting import ReferenceCost
from .config import Condition, ConfigError, ExperimentConfig
from .env import LocalEnvironment
from .events import EventLog
from .llm import ClientFactory, ScriptedClient
from .separate import LocalPeers, PeerProvider
from .swarm import Swarm


@dataclass
class TrialOutcome:
    reward: float | None  # from the benchmark's verifier; None if it did not run
    agent: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def success(self) -> bool | None:
        return None if self.reward is None else self.reward >= 1.0


class Benchmark(Protocol):
    def tasks(self) -> list[str]: ...

    async def run_trial(
        self, task: str, condition: Condition, run_dir: Path, max_cost: float | None
    ) -> TrialOutcome: ...


def build_swarm(
    config: ExperimentConfig, condition: Condition, env, clients: ClientFactory,
    log: EventLog, max_cost: float | None, peers: PeerProvider | None = None,
) -> Swarm:
    table = config.swarm.reference_cost
    reference = ReferenceCost.load(config.resolve(table)) if table else None
    return Swarm(
        condition, config.swarm, env, clients, log,
        reference=reference, pricing=config.pricing, max_cost_usd=max_cost, peers=peers,
    )


# ---------------------------------------------------------------- mock


@dataclass(frozen=True)
class MockTask:
    instruction: str
    check: str  # shell command; exit code 0 means success
    files: dict[str, str] = field(default_factory=dict)


MOCK_TASKS = {
    "mock-write-answer": MockTask(
        "Write the number 42 to answer.txt.", "grep -qx 42 answer.txt"
    ),
}


def demo_script(condition: Condition) -> Callable[[str], ScriptedClient]:
    """Fixed behaviour for MOCK_TASKS. It exercises the plumbing, not any hypothesis."""

    def client(worker: str) -> ScriptedClient:
        solve = [["write_file", {"path": "answer.txt", "content": "42\n"}]]
        if not condition.coordination:
            return ScriptedClient([{"calls": solve}])
        claim = [["board_post", {"type": "claim", "text": "I write answer.txt",
                                 "deliverables": ["answer.txt"]}]]
        vote = []
        if condition.completion_voting:
            vote = [{"calls": [["vote_done", {}]], "delay": 0.05}]
        if worker == "w1":
            commit = "git add -A && git commit -qm answer"
            steps = [
                {"calls": claim},
                {"calls": solve + [["shell", {"command": commit}]]},
                {"calls": [["integrate", {"title": "answer"}]]},
                *vote,
            ]
        else:
            vote = [{**v, "delay": 1.0} for v in vote]
            steps = [{"calls": claim}, *vote]
        return ScriptedClient(steps)

    return client


class MockBenchmark:
    """Runs on the local machine with scripted or caller-supplied clients."""

    def __init__(
        self,
        config: ExperimentConfig,
        tasks: dict[str, MockTask] | None = None,
        clients: Callable[[Condition], ClientFactory] = demo_script,
    ):
        self.config, self._tasks, self.clients = config, tasks or MOCK_TASKS, clients

    def tasks(self) -> list[str]:
        return list(self._tasks)

    async def run_trial(
        self, task: str, condition: Condition, run_dir: Path, max_cost: float | None
    ) -> TrialOutcome:
        spec = self._tasks[task]
        log = EventLog(run_dir / "artifacts" / "events.jsonl")
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp).resolve() / "app"
            workdir.mkdir()
            for name, content in spec.files.items():
                (workdir / name).write_text(content)
            env = LocalEnvironment(str(workdir))
            settings = self.config.swarm
            local = type(settings)(**{**settings.__dict__, "workdir": str(workdir),
                                      "state_dir": str(Path(tmp).resolve() / "state")})
            config = type(self.config)(**{**self.config.__dict__, "swarm": local})
            peers = LocalPeers() if condition.workspace == "separate" else None
            swarm = build_swarm(
                config, condition, env, self.clients(condition), log, max_cost, peers
            )
            try:
                agent = await swarm.run(spec.instruction)
            except Exception as error:
                return TrialOutcome(None, swarm.result(), f"{type(error).__name__}: {error}")
            check = await env.exec(spec.check)
        return TrialOutcome(1.0 if check.ok else 0.0, agent, metadata={"benchmark": "mock"})


# ---------------------------------------------------------------- Terminal-Bench 2.1


def read_task_list(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]


class TerminalBench:
    """One `harbor run` per trial, with our swarm as a custom Harbor agent.

    Harbor builds or pulls the task image, runs the agent inside one container and
    then runs the task's own verifier.
    """

    def __init__(self, config: ExperimentConfig, config_path: Path, *, allow_paid_calls: bool):
        self.config, self.config_path = config, config_path.resolve()
        self.allow_paid_calls = allow_paid_calls
        if not config.benchmark.tasks_dir:
            raise ConfigError("set benchmark.tasks_dir to your terminal-bench-2-1/tasks checkout")
        self.tasks_dir = config.resolve(config.benchmark.tasks_dir)

    def tasks(self) -> list[str]:
        names = read_task_list(self.config.resolve(self.config.benchmark.task_list))
        missing = [n for n in names if not (self.tasks_dir / n / "task.toml").is_file()]
        if missing:
            raise ConfigError(f"tasks not found under {self.tasks_dir}: {missing}")
        return names

    def horizon(self, task: str) -> float:
        with (self.tasks_dir / task / "task.toml").open("rb") as f:
            official = tomllib.load(f).get("agent", {}).get("timeout_sec")
        if not official:
            raise ConfigError(f"{task}: task.toml has no agent timeout")
        return official * self.config.swarm.horizon_fraction

    def command(self, task: str, run_dir: Path) -> list[str]:
        benchmark = self.config.benchmark
        return [
            *shlex.split(benchmark.harbor_command), "run",
            "-p", str(self.tasks_dir / task),
            "-a", "swarm_delegation.harbor_agent:SwarmHarborAgent",
            "--ak", f"trial_file={run_dir / 'artifacts' / 'trial.json'}",
            "--jobs-dir", str(run_dir / "artifacts" / "harbor"),
            "--job-name", "job",
            "--n-concurrent", "1",
            "--agent-timeout-multiplier", str(benchmark.agent_timeout_multiplier),
            "--yes",
            *benchmark.extra_harbor_args,
        ]

    async def run_trial(
        self, task: str, condition: Condition, run_dir: Path, max_cost: float | None
    ) -> TrialOutcome:
        run_dir = run_dir.resolve()
        artifacts = run_dir / "artifacts"
        artifacts.mkdir(parents=True, exist_ok=True)
        trial = {
            "experiment": str(self.config_path),
            "condition": condition.name,
            "run_dir": str(run_dir),
            "max_cost_usd": max_cost,
            "allow_paid_calls": self.allow_paid_calls,
        }
        if self.config.swarm.horizon_fraction is not None:
            trial["horizon_sec"] = self.horizon(task)
        (artifacts / "trial.json").write_text(json.dumps(trial))
        source = str(Path(__file__).resolve().parents[1])
        path = os.pathsep.join(filter(None, [source, os.environ.get("PYTHONPATH")]))
        with (artifacts / "harbor.log").open("wb") as log:
            try:
                process = await asyncio.create_subprocess_exec(
                    *self.command(task, run_dir), stdout=log, stderr=log,
                    env={**os.environ, "PYTHONPATH": path},
                )
            except OSError as error:
                return TrialOutcome(None, error=f"cannot start harbor: {error}")
            code = await process.wait()
        return read_harbor_job(artifacts / "harbor" / "job", run_dir, code)


def read_harbor_job(job_dir: Path, run_dir: Path, exit_code: int) -> TrialOutcome:
    agent_file = run_dir / "artifacts" / "agent.json"
    agent = json.loads(agent_file.read_text()) if agent_file.exists() else {}
    results = sorted(job_dir.glob("*/result.json"))
    if len(results) != 1:
        return TrialOutcome(
            None, agent, f"expected one Harbor trial result, found {len(results)} "
            f"(exit code {exit_code}); see artifacts/harbor.log",
        )
    data = json.loads(results[0].read_text())
    rewards = (data.get("verifier_result") or {}).get("rewards") or {}
    exception = data.get("exception_info") or {}
    error = None
    if exception:
        error = f"{exception.get('exception_type')}: {exception.get('exception_message')}"
    if not agent and error is None:
        error = "the agent left no result"
    metadata = {
        "benchmark": "terminal-bench-2.1",
        "task_checksum": data.get("task_checksum"),
        "harbor_trial": str(results[0].parent),
        "agent_timeout": "AgentTimeout" in (exception.get("exception_type") or ""),
    }
    return TrialOutcome(rewards.get("reward"), agent, error, metadata)
