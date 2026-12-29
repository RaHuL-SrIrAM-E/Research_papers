"""Provider-independent model client, retries and a scripted client for tests.

`shared.llm_clients.LLMClient` is text-in, text-out; agents need tool calls, so
this richer interface stays with the paper until a second paper needs it.

A conversation is a list of items. Every item has a "type": "message" (role,
text), "tool_call" (call_id, name, arguments), "tool_result" (call_id, output)
or "opaque" (provider data that must be sent back unchanged).
"""

import asyncio
import importlib
import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .config import ConfigError, ModelConfig

Item = dict[str, Any]


def message(role: str, text: str) -> Item:
    return {"type": "message", "role": role, "text": text}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: str  # JSON text, as providers send it


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0  # includes cached and cache-write tokens
    output_tokens: int = 0  # includes reasoning tokens
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0


@dataclass(frozen=True)
class LLMRequest:
    system: str
    items: list[Item]
    tools: tuple[ToolSpec, ...] = ()
    response_schema: dict[str, Any] | None = None  # structured output
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class LLMResponse:
    items: list[Item]
    usage: Usage
    model: str
    request_id: str | None = None
    status: str = "completed"
    retries: int = 0

    @property
    def tool_calls(self) -> list[ToolCall]:
        return [
            ToolCall(i["call_id"], i["name"], i["arguments"])
            for i in self.items
            if i["type"] == "tool_call"
        ]

    @property
    def text(self) -> str:
        return "".join(i["text"] for i in self.items if i["type"] == "message")


class LLMError(Exception):
    retryable = False

    def __init__(self, message: str, *, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class LLMTimeout(LLMError):
    retryable = True


class LLMRateLimit(LLMError):
    retryable = True


class LLMServerError(LLMError):
    retryable = True


class LLMClient(Protocol):
    async def complete(self, request: LLMRequest) -> LLMResponse: ...


class RetryingClient:
    def __init__(
        self,
        inner: LLMClient,
        *,
        max_retries: int = 4,
        base_delay: float = 2.0,
        max_delay: float = 60.0,
        sleep: Callable = asyncio.sleep,
    ):
        self.inner, self.max_retries, self.sleep = inner, max_retries, sleep
        self.base_delay, self.max_delay = base_delay, max_delay

    async def complete(self, request: LLMRequest) -> LLMResponse:
        for attempt in range(self.max_retries + 1):
            try:
                response = await self.inner.complete(request)
            except LLMError as error:
                if not error.retryable or attempt == self.max_retries:
                    raise
                delay = error.retry_after or self.base_delay * 2**attempt
                await self.sleep(min(delay, self.max_delay) * random.uniform(1.0, 1.25))
            else:
                return LLMResponse(**{**response.__dict__, "retries": attempt})
        raise AssertionError("unreachable")


Step = dict[str, Any] | BaseException | Callable[[LLMRequest], dict[str, Any]]


class ScriptedClient:
    """Plays back fixed steps. A step is {"calls": [[name, args], ...], "text": str,
    "usage": {...}}, an exception to raise, or a function of the request returning a step.
    """

    def __init__(self, steps: list[Step], *, final_text: str = "done"):
        self.steps, self.final_text = list(steps), final_text
        self.requests: list[LLMRequest] = []
        self._calls = 0

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(LLMRequest(**{**request.__dict__, "items": list(request.items)}))
        step = self.steps.pop(0) if self.steps else {"text": self.final_text}
        if callable(step):
            step = step(request)
        if isinstance(step, BaseException):
            raise step
        await asyncio.sleep(step.get("delay", 0))
        while "until" in step and not step["until"]():  # order workers without timing
            await asyncio.sleep(0.01)
        items: list[Item] = []
        for name, arguments in step.get("calls", []):
            self._calls += 1
            raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
            call_id = f"call_{self._calls}"
            items.append({"type": "tool_call", "call_id": call_id, "name": name, "arguments": raw})
        if "text" in step or not items:
            items.append(message("assistant", step.get("text", "")))
        usage = Usage(**step.get("usage", {"input_tokens": 100, "output_tokens": 10}))
        return LLMResponse(items, usage, "scripted", status=step.get("status", "completed"))


ClientFactory = Callable[[str], LLMClient]  # worker name -> client


def client_factory(config: ModelConfig, *, base_dir: Path) -> ClientFactory:
    """Build one client per worker from configuration. Makes no request."""
    if config.provider == "scripted":
        if not config.script:
            raise ConfigError("the scripted provider needs model.script")
        scripts = json.loads((base_dir / config.script).read_text())
        return lambda worker: ScriptedClient(scripts.get(worker, []))
    if config.provider == "openai_responses":
        from .openai_responses import OpenAIResponsesClient

        inner: LLMClient = OpenAIResponsesClient(config)
    elif ":" in config.provider:
        module, _, name = config.provider.partition(":")
        inner = getattr(importlib.import_module(module), name)(config)
    else:
        raise ConfigError(f"unknown provider {config.provider!r}")
    client = RetryingClient(inner, max_retries=config.max_retries)
    return lambda worker: client
