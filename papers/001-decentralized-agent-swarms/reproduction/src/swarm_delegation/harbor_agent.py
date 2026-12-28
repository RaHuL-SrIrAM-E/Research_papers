"""Harbor custom agent. Imported by Harbor (Python 3.12+), never by the core package."""

import json
from dataclasses import replace
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from . import __version__
from .benchmark import build_swarm
from .config import ConfigError, load_experiment
from .env import ExecResult
from .events import EventLog
from .llm import client_factory
from .separate import DockerPeers


class HarborEnvironment:
    def __init__(self, environment: BaseEnvironment):
        self.environment = environment

    async def get_file(self, remote: str, local: Path) -> None:
        await self.environment.download_file(remote, local)

    async def put_file(self, local: Path, remote: str) -> None:
        await self.environment.upload_file(local, remote)

    async def exec(self, command, *, cwd=None, env=None, timeout=60.0) -> ExecResult:
        try:
            result = await self.environment.exec(
                command, cwd=cwd, env=env, timeout_sec=max(1, int(timeout))
            )
        except Exception as error:  # Harbor raises on timeout
            return ExecResult(124, "", f"{type(error).__name__}: {error}")
        return ExecResult(result.return_code, result.stdout or "", result.stderr or "")


class SwarmHarborAgent(BaseAgent):
    def __init__(self, logs_dir: Path, *args, trial_file: str | None = None, **kwargs):
        super().__init__(logs_dir, *args, **kwargs)
        if not trial_file:
            raise ConfigError("run this agent through `python -m swarm_delegation run`")
        self.trial = json.loads(Path(trial_file).read_text())

    @staticmethod
    def name() -> str:
        return "swarm-delegation"

    def version(self) -> str:
        return __version__

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        trial = self.trial
        config_path = Path(trial["experiment"])
        config = load_experiment(config_path)
        if config.model.provider != "scripted" and not trial["allow_paid_calls"]:
            raise ConfigError("paid model calls were not allowed for this trial")
        if "horizon_sec" in trial:
            swarm_settings = replace(config.swarm, horizon_sec=trial["horizon_sec"])
            config = replace(config, swarm=swarm_settings)
        condition = next(c for c in config.conditions if c.name == trial["condition"])
        artifacts = Path(trial["run_dir"]) / "artifacts"
        log = EventLog(artifacts / "events.jsonl")
        swarm = build_swarm(
            config, condition, HarborEnvironment(environment),
            client_factory(config.model, base_dir=config.base_dir), log, trial["max_cost_usd"],
            DockerPeers() if condition.workspace == "separate" else None,
        )
        try:
            await swarm.run(instruction)
        except BaseException as error:
            log.log("run_error", error=f"{type(error).__name__}: {error}")
            raise
        finally:  # also on Harbor's agent timeout
            result = swarm.result()
            (artifacts / "agent.json").write_text(json.dumps(result, indent=2))
            usage = result["usage"]
            context.n_input_tokens = usage.get("input_tokens")
            context.n_cache_tokens = usage.get("cached_input_tokens")
            context.n_output_tokens = usage.get("output_tokens")
            context.cost_usd = usage.get("cost_usd")
