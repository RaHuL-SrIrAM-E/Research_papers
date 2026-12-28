"""Pre-merge verification. The paper does not say what it checks (U3).

Never point this at the benchmark's own tests: agents would gain a signal they
did not have in the study.
"""

from dataclasses import dataclass
from typing import Protocol

from .env import Environment


@dataclass(frozen=True)
class Verification:
    passed: bool
    status: str  # "passed", "failed" or "not_configured"
    output: str = ""


class Verifier(Protocol):
    async def verify(self, env: Environment, checkout: str) -> Verification: ...


class NoVerification:
    async def verify(self, env: Environment, checkout: str) -> Verification:
        return Verification(True, "not_configured")


class CommandVerifier:
    def __init__(self, command: str, timeout: float = 300.0):
        self.command, self.timeout = command, timeout

    async def verify(self, env: Environment, checkout: str) -> Verification:
        result = await env.exec(self.command, cwd=checkout, timeout=self.timeout)
        status = "passed" if result.ok else "failed"
        return Verification(result.ok, status, result.output[-4000:])
