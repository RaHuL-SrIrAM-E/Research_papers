"""Run one condition on one task."""

import asyncio
import posixpath
from collections.abc import Callable
from typing import Any

from . import prompts
from .accounting import AdjustedClock, Totals
from .agent import LLMAgent, RunState
from .config import Condition, Pricing, SwarmSettings
from .coordination import Hub, VoteTracker
from .env import Environment
from .events import EventLog
from .gitrepo import GitWorkspace
from .llm import ClientFactory
from .metrics import duplicate_prs, racing_claims
from .tools import Toolbox
from .verification import CommandVerifier


class Swarm:
    def __init__(
        self,
        condition: Condition,
        settings: SwarmSettings,
        env: Environment,
        clients: ClientFactory,
        log: EventLog,
        *,
        reference: Callable[[int, int], float] | None = None,
        pricing: Pricing | None = None,
        max_cost_usd: float | None = None,
    ):
        self.condition, self.settings, self.env, self.clients = condition, settings, env, clients
        self.log, self.reference = log, reference
        self.pricing, self.max_cost_usd = pricing, max_cost_usd
        self.names = [f"w{i + 1}" for i in range(condition.n_agents)]
        self.git: GitWorkspace | None = None
        self.state: RunState | None = None
        self.uncommitted: list[str] = []

    async def _workdir(self) -> str:
        if self.settings.workdir != "auto":
            return self.settings.workdir
        result = await self.env.exec("pwd", timeout=30)
        return result.stdout.strip()

    async def _ensure_git(self) -> None:
        if (await self.env.exec("command -v git", timeout=30)).ok:
            return
        if self.settings.git_install_command:
            self.log.log("installing_git", command=self.settings.git_install_command)
            await self.env.exec(self.settings.git_install_command, timeout=600)
        if not (await self.env.exec("command -v git", timeout=30)).ok:
            raise RuntimeError("git is not available in the task environment")

    async def run(self, task: str) -> dict[str, Any]:
        workdir = await self._workdir()
        condition, settings = self.condition, self.settings
        if condition.coordination:
            await self._ensure_git()
            verifier = None
            if settings.verify_command:
                verifier = CommandVerifier(settings.verify_command, settings.tool_timeout_sec)
            self.git = GitWorkspace(
                self.env, workdir, settings.state_dir, self.log,
                verifier=verifier, max_file_mb=settings.max_snapshot_file_mb,
            )
            await self.git.setup(self.names)
        hub = Hub(self.names, self.log, board_view_limit=settings.board_view_limit)
        clock = AdjustedClock(condition.n_agents, self.reference)  # starts after setup
        state = RunState(
            condition, settings, clock, hub, VoteTracker(self.log), self.log,
            self.pricing, self.max_cost_usd, Totals(), {},
        )
        self.state = state
        for name in self.names:
            cwd = self.git.worktrees[name] if self.git else posixpath.normpath(workdir)
            toolbox = Toolbox(
                name, cwd, condition, settings, self.env, hub, self.git, state.votes
            )
            peers = [p for p in self.names if p != name]
            system = prompts.system_prompt(condition, name, peers, cwd, workdir)
            self.log.log("system_prompt", worker=name, text=system)
            state.agents[name] = LLMAgent(
                name, self.clients(name), toolbox, system, task, state
            )
        await asyncio.gather(*(agent.run() for agent in state.agents.values()))
        state.check_limits()
        if state.stop_reason is None:
            statuses = {a.status for a in state.agents.values()}
            if statuses == {"failed"}:
                state.stop("all_workers_failed")
            elif statuses == {"done"}:
                state.stop("agent_finished")
            else:
                state.stop("workers_stopped")
        if self.git:
            self.uncommitted = await self.git.uncommitted()
        return self.result()

    def result(self) -> dict[str, Any]:
        """Safe to call at any point, including after cancellation."""
        state = self.state
        if state is None:
            return {"stop_reason": "setup_failed", "usage": Totals().as_dict()}
        merges = self.log.of("merge")
        rejected = self.log.of("merge_rejected")
        duplicate, prs = duplicate_prs(self.log.of("pr"))
        racing, claims = racing_claims(state.hub.claims)
        return {
            "stop_reason": state.stop_reason or "cancelled",
            "usage": state.totals.as_dict(),
            "wall_time_sec": state.clock.wall(),
            "adjusted_time_sec": state.clock.adjusted(),
            "workers": {
                n: {"status": a.status, "error": a.error} for n, a in state.agents.items()
            },
            "failures": [a.error for a in state.agents.values() if a.error],
            "merges": len(merges),
            "merge_rejections": [{"worker": e["worker"], "reason": e["reason"]} for e in rejected],
            "verification": [e["verification"] for e in merges + rejected],
            "ownership_violations": sum(len(e["ownership_violations"]) for e in merges),
            "prs": prs,
            "duplicate_prs_proxy": duplicate,
            "claims": claims,
            "racing_claims_proxy": racing,
            "votes": len(self.log.of("vote")),
            "uncommitted_task_dir_changes": self.uncommitted,
            "prompt_version": prompts.PROMPT_VERSION,
        }
