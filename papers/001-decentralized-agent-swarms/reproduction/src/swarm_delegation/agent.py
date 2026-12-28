"""One worker's execution loop (Algorithm 1)."""

import asyncio
import time
from dataclasses import dataclass
from typing import Protocol

from . import prompts
from .accounting import AdjustedClock, Totals, call_cost
from .config import Condition, Pricing, SwarmSettings
from .coordination import Hub, VoteTracker
from .events import EventLog
from .llm import LLMClient, LLMError, LLMRequest, message
from .tools import Toolbox


class Agent(Protocol):
    name: str
    status: str  # running, waiting, done, failed or stopped
    error: str | None

    async def run(self) -> None: ...


@dataclass
class RunState:
    """What all workers of one run share."""

    condition: Condition
    settings: SwarmSettings
    clock: AdjustedClock
    hub: Hub
    votes: VoteTracker
    log: EventLog
    pricing: Pricing | None
    max_cost_usd: float | None
    totals: Totals
    agents: dict[str, "LLMAgent"]
    stop_reason: str | None = None

    def stop(self, reason: str) -> None:
        if self.stop_reason is None:
            self.stop_reason = reason
            self.log.log("stop", reason=reason)

    def check_limits(self) -> bool:
        """True once the run is over."""
        if self.stop_reason is None:
            if self.condition.completion_voting and self.votes.passed(self.active()):
                self.stop("vote")
            elif self.clock.adjusted() >= self.settings.horizon_sec:
                self.stop("time_limit")
            elif self.clock.wall() >= self.settings.wall_limit_sec:
                self.stop("wall_limit")
            elif self.max_cost_usd is not None and self.totals.cost_usd >= self.max_cost_usd:
                self.stop("budget_exceeded")
        return self.stop_reason is not None

    def active(self) -> set[str]:
        return {n for n, a in self.agents.items() if a.status in ("running", "waiting")}

    def wall_left(self) -> float:
        return max(0.01, self.settings.wall_limit_sec - self.clock.wall())


class LLMAgent:
    def __init__(
        self, name: str, client: LLMClient, toolbox: Toolbox, system: str, task: str,
        state: RunState,
    ):
        self.name, self.client, self.toolbox, self.system = name, client, toolbox, system
        self.state = state
        self.items = [message("user", prompts.KICKOFF.format(instruction=task))]
        self.status, self.error = "running", None

    async def run(self) -> None:
        try:
            await self._loop()
        except asyncio.CancelledError:
            self.status = "stopped"
            raise
        except Exception as error:  # one worker's failure must not end the run
            self.status, self.error = "failed", f"{type(error).__name__}: {error}"
            self.state.log.log("worker_failed", worker=self.name, error=self.error)

    def _deliver(self, kinds: tuple[str, ...] | None = None) -> str:
        return self.state.hub.deliver(self.name, kinds=kinds)

    async def _loop(self) -> None:
        state, settings = self.state, self.state.settings
        turn_start = True
        for _ in range(settings.max_steps_per_worker):
            if state.check_limits():
                break
            if turn_start and (updates := self._deliver()):
                self.items.append(message("user", updates))
            turn_start = False
            response, known = await self._call_model()
            if response is None:
                return
            self.items.extend(response.items)
            if response.usage.input_tokens >= settings.max_context_tokens:
                self.status, self.error = "stopped", "context_limit"
                state.log.log("context_limit", worker=self.name)
                return
            if response.tool_calls:
                await self._run_tools(response.tool_calls, known)
                continue
            if response.status == "incomplete":  # cut off, not a decision to stop
                self.items.append(message("user", prompts.CUT_OFF))
                continue
            if not state.condition.coordination:
                self.status = "done"
                return
            if not await self._wait():
                break
            turn_start = True
            if not state.hub.inboxes[self.name].pending:
                self.items.append(message("user", prompts.CONTINUE))
        else:
            state.log.log("max_steps", worker=self.name)
        self.status = "stopped"

    async def _call_model(self):
        state = self.state
        inbox = state.hub.inboxes[self.name]
        known = set(inbox.known_claims)  # what had reached this worker at issue time
        request = LLMRequest(
            self.system, self.items, self.toolbox.specs, metadata={"worker": self.name}
        )
        started = time.monotonic()
        try:
            response = await asyncio.wait_for(self.client.complete(request), state.wall_left())
        except TimeoutError:
            state.stop("wall_limit")
            state.log.log("llm_call_abandoned", worker=self.name, note="usage unknown")
            self.status = "stopped"
            return None, known
        except LLMError as error:
            state.log.log("llm_error", worker=self.name, error=str(error),
                          latency=time.monotonic() - started)
            raise
        latency = time.monotonic() - started  # includes retries and backoff (Eq. 2)
        cost = call_cost(response.usage, state.pricing)
        state.totals.add(response.usage, cost, response.retries)
        delta = state.clock.charge(latency, response.usage)
        state.log.log(
            "llm_call", worker=self.name, model=response.model, request_id=response.request_id,
            status=response.status, latency=latency, compensation=delta, cost_usd=cost,
            retries=response.retries, usage=response.usage.__dict__, output=response.items,
        )
        return response, known

    async def _run_tools(self, calls, known: set[int]) -> None:
        state = self.state
        for call in calls:
            started = time.monotonic()
            if state.check_limits():
                output = "not run: the run has ended"
            else:
                outcome = await self.toolbox.run(
                    call.name, call.arguments, known=known, timeout=state.wall_left()
                )
                output = outcome.output
                state.log.log(
                    "tool", worker=self.name, name=call.name, arguments=call.arguments,
                    ok=outcome.ok, output=output, duration=time.monotonic() - started,
                )
                updates = ""
                if outcome.coordination:
                    updates = self._deliver()
                elif state.condition.fast_dm:  # rule D
                    updates = self._deliver(("dm",))
                if updates:
                    output = f"{output}\n\n[updates]\n{updates}"
            self.items.append({"type": "tool_result", "call_id": call.call_id, "output": output})

    async def _wait(self) -> bool:
        """Sleep until an update arrives or the idle timeout. False if the run ended."""
        state = self.state
        inbox = state.hub.inboxes[self.name]
        self.status = "waiting"
        deadline = state.clock.wall() + state.settings.idle_timeout_sec
        while not state.check_limits():
            if inbox.pending or state.clock.wall() >= deadline:
                self.status = "running"
                return True
            try:
                await asyncio.wait_for(inbox.arrived.wait(), 0.05)
            except TimeoutError:
                pass
        return False
