"""Where agents run commands: a local directory (tests) or a benchmark container."""

import asyncio
import os
import shlex
import shutil
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class ExecResult:
    code: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def output(self) -> str:
        return self.stdout + self.stderr


class Environment(Protocol):
    async def exec(
        self,
        command: str,
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float = 60.0,
    ) -> ExecResult: ...


class TransferableEnvironment(Environment, Protocol):
    """Needed only for separate workspaces."""

    async def get_file(self, remote: str, local: Path) -> None: ...

    async def put_file(self, local: Path, remote: str) -> None: ...


class LocalEnvironment:
    """Runs on this machine with NO isolation. For tests and scripted agents only."""

    def __init__(self, root: str):
        self.root = str(root)

    async def get_file(self, remote: str, local: Path) -> None:
        shutil.copyfile(remote, local)

    async def put_file(self, local: Path, remote: str) -> None:
        shutil.copyfile(local, remote)

    async def exec(
        self,
        command: str,
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float = 60.0,
    ) -> ExecResult:
        # API keys must never be visible to agent commands.
        base = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
        base["HOME"] = self.root
        process = await asyncio.create_subprocess_exec(
            "bash",
            "-c",
            command,
            cwd=cwd or self.root,
            env={**base, **(env or {})},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            out, err = await asyncio.wait_for(process.communicate(), timeout)
        except (TimeoutError, asyncio.CancelledError) as error:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
            return ExecResult(124, "", f"timed out after {timeout:.0f}s")
        return ExecResult(
            process.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")
        )


def q(value: str) -> str:
    return shlex.quote(value)
