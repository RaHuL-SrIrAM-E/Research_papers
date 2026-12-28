"""Experiment configuration, loaded from TOML. Unknown keys are errors."""

import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from .channels import ALL_CHANNELS, BOARD, DIRECT, PR


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class ModelConfig:
    provider: str = "openai_responses"  # or "scripted", or "package.module:factory"
    model: str = "gpt-6-luna"
    api_key_env: str = "OPENAI_API_KEY"  # the *name* of the variable, never the key
    base_url: str = "https://api.openai.com/v1"
    reasoning_effort: str = "medium"
    max_output_tokens: int = 32_000
    temperature: float | None = None
    request_timeout_sec: float = 600.0
    max_retries: int = 4
    script: str | None = None  # scripted provider only


@dataclass(frozen=True)
class Pricing:
    """US dollars per million tokens."""

    input: float
    cached_input: float
    output: float
    cache_write: float | None = None


@dataclass(frozen=True)
class SwarmSettings:
    horizon_sec: float = 900.0  # adjusted time (App. J.2)
    horizon_fraction: float | None = None  # of each task's official timeout (App. C)
    wall_limit_sec: float = 3600.0  # hard safety cap, not from the paper
    idle_timeout_sec: float = 600.0  # Table 7
    board_view_limit: int = 30  # U2
    push_pr_updates: bool = True  # unspecified: are PR events delivered, or only read?
    tool_timeout_sec: float = 300.0
    tool_output_chars: int = 20_000
    max_context_tokens: int = 800_000
    max_steps_per_worker: int = 2_000  # safety cap
    verify_command: str | None = None  # U3: none means fast-forwardable is enough
    workdir: str = "auto"
    state_dir: str = "/tmp/swarm-state"
    max_snapshot_file_mb: int = 20
    git_install_command: str | None = None
    reference_cost: str = "reference_cost_qwen3.8-27b.toml"  # App. J.2


@dataclass(frozen=True)
class Condition:
    name: str
    n_agents: int
    coordination: bool  # Git branches, PRs, Board and direct messages
    ownership_rule: bool = False  # O: instruction only (Table 10)
    fast_dm: bool = False  # D
    completion_voting: bool = False  # V
    channels: tuple[str, ...] = ALL_CHANNELS  # Full
    workspace: str = "shared"  # or "separate": one container per worker

    def __post_init__(self) -> None:
        object.__setattr__(self, "channels", tuple(self.channels))
        if self.workspace not in ("shared", "separate"):
            raise ConfigError("workspace must be shared or separate")
        if set(self.channels) - set(ALL_CHANNELS) or PR not in self.channels:
            raise ConfigError(f"channels must include pr and be among {list(ALL_CHANNELS)}")
        if self.ownership_rule and not {BOARD, DIRECT} <= set(self.channels):
            raise ConfigError("the ownership rule needs the board and direct channels")
        if self.fast_dm and DIRECT not in self.channels:
            raise ConfigError("fast DM delivery needs the direct channel")
        if self.n_agents < 1:
            raise ConfigError("n_agents must be at least 1")
        if not self.coordination:
            if self.n_agents != 1:
                raise ConfigError("more than one agent needs coordination")
            if self.ownership_rule or self.fast_dm or self.completion_voting:
                raise ConfigError("delegation rules need coordination")


@dataclass(frozen=True)
class Budget:
    max_cost_usd_per_run: float | None = 2.0
    max_cost_usd_total: float | None = 100.0


@dataclass(frozen=True)
class BenchmarkConfig:
    kind: str = "terminal_bench"  # or "mock"
    tasks_dir: str = ""  # local checkout of terminal-bench-2-1/tasks
    task_list: str = "tasks_tb21.txt"
    harbor_command: str = "harbor"
    agent_timeout_multiplier: float = 4.0
    extra_harbor_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExperimentConfig:
    name: str
    model: ModelConfig
    pricing: Pricing | None
    swarm: SwarmSettings
    budget: Budget
    benchmark: BenchmarkConfig
    conditions: tuple[Condition, ...]
    judge: ModelConfig = ModelConfig(model="gpt-6.1-sol")
    judge_pricing: Pricing | None = None
    rounds: int = 3
    seed: int = 0
    base_dir: Path = field(default=Path("."))

    def resolve(self, path: str) -> Path:
        p = Path(path).expanduser()
        return p if p.is_absolute() else self.base_dir / p

    def public(self) -> dict[str, Any]:
        """JSON-safe copy for run records. Holds no secrets."""
        data = asdict(self)
        data["base_dir"] = str(self.base_dir)
        return data


def build(cls: type, data: dict[str, Any], where: str) -> Any:
    known = {f.name for f in fields(cls)}
    unknown = set(data) - known
    if unknown:
        raise ConfigError(f"unknown keys in {where}: {sorted(unknown)}")
    try:
        return cls(**data)
    except TypeError as error:
        raise ConfigError(f"{where}: {error}") from error


def load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as f:
        return tomllib.load(f)


def load_experiment(path: Path | str) -> ExperimentConfig:
    path = Path(path).resolve()
    data = load_toml(path)
    base = path.parent
    conditions = []
    for name in data.pop("conditions", []):
        raw = load_toml(base / name)
        if set(raw) != {"condition"}:
            raise ConfigError(f"{name} may only contain a [condition] table")
        conditions.append(build(Condition, raw["condition"], name))
    if not conditions or len({c.name for c in conditions}) != len(conditions):
        raise ConfigError("need at least one condition, with unique names")
    benchmark = dict(data.pop("benchmark", {}))
    if "extra_harbor_args" in benchmark:
        benchmark["extra_harbor_args"] = tuple(benchmark["extra_harbor_args"])
    pricing = data.pop("pricing", None)
    head = data.pop("experiment", {})
    judge = data.pop("judge", None)
    judge_pricing = data.pop("judge_pricing", None)
    parts = {
        "model": build(ModelConfig, data.pop("model", {}), "[model]"),
        "pricing": build(Pricing, pricing, "[pricing]") if pricing else None,
        "swarm": build(SwarmSettings, data.pop("swarm", {}), "[swarm]"),
        "budget": build(Budget, data.pop("budget", {}), "[budget]"),
        "benchmark": build(BenchmarkConfig, benchmark, "[benchmark]"),
    }
    if judge:
        parts["judge"] = build(ModelConfig, judge, "[judge]")
    if judge_pricing:
        parts["judge_pricing"] = build(Pricing, judge_pricing, "[judge_pricing]")
    if data:
        raise ConfigError(f"unknown tables: {sorted(data)}")
    extra = {"conditions": tuple(conditions), "base_dir": base}
    return build(ExperimentConfig, {**head, **parts, **extra}, "[experiment]")
