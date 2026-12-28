"""Separate workspaces: one environment per worker (§2.1, App. A).

`main` stays in the graded environment. Each worker has its own clone, and commits
move between them as Git bundles, which stand in for pushing to and fetching from
the paper's Gitea server.
"""

import asyncio
import json
import posixpath
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Protocol

from .env import Environment, ExecResult, LocalEnvironment, q
from .gitrepo import GitError, GitWorkspace, MergeResult, PullRequest


def git_at(git_dir: str) -> str:
    return f"git -c safe.directory='*' --git-dir={q(git_dir)}"


class PeerProvider(Protocol):
    async def start(self, primary: Environment, workdir: str, names: list[str]) -> dict: ...

    async def close(self) -> None: ...


class LocalPeers:
    """Separate directories on this machine. NOT isolation: for tests and mock runs only."""

    def __init__(self) -> None:
        self.root: Path | None = None

    async def start(self, primary, workdir, names):
        self.root = Path(tempfile.mkdtemp(prefix="swarm-peers-")).resolve()
        environments = {}
        for name in names:
            copy = self.root / name / "app"
            shutil.copytree(workdir, copy, symlinks=True)
            environments[name] = LocalEnvironment(str(copy))
            environments[name].state_dir = str(self.root / name / "state")
        return environments

    async def close(self) -> None:
        if self.root:
            shutil.rmtree(self.root, ignore_errors=True)


async def docker(*args: str, timeout: float = 600.0) -> ExecResult:
    process = await asyncio.create_subprocess_exec(
        "docker", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        process.kill()
        await process.wait()
        return ExecResult(124, "", f"timed out after {timeout:.0f}s")
    return ExecResult(
        process.returncode, out.decode(errors="replace"), err.decode(errors="replace")
    )


class DockerContainer:
    def __init__(self, container: str):
        self.container = container

    async def exec(self, command, *, cwd=None, env=None, timeout=60.0) -> ExecResult:
        args = ["exec"]
        if cwd:
            args += ["-w", cwd]
        for key, value in (env or {}).items():
            args += ["-e", f"{key}={value}"]
        # `timeout` runs inside the container, so the command really stops there.
        inner = f"timeout -s KILL {max(1, int(timeout))} bash -c {q(command)}"
        result = await docker(*args, self.container, "sh", "-c", inner, timeout=timeout + 30)
        if result.code == 137:
            return ExecResult(124, result.stdout, result.stderr + f"\ntimed out after {timeout}s")
        return result

    async def _copy(self, source: str, target: str) -> None:
        result = await docker("cp", source, target)
        if not result.ok:
            raise GitError(f"docker cp failed: {result.output.strip()}")

    async def get_file(self, remote: str, local: Path) -> None:
        await self._copy(f"{self.container}:{remote}", str(local))

    async def put_file(self, local: Path, remote: str) -> None:
        await self._copy(str(local), f"{self.container}:{remote}")


class DockerPeers:
    """One more container per worker, started like the graded one: same image,
    entrypoint, command, CPU and memory limits and network. Requires that the graded
    environment is a local Docker container whose hostname is its container id.
    Containers share one Docker network; agents are not told each other's addresses.
    """

    LABEL = "swarm-delegation.peer"

    def __init__(self) -> None:
        self.containers: list[str] = []

    async def start(self, primary, workdir, names):
        hostname = (await primary.exec("cat /etc/hostname", timeout=30)).stdout.strip()
        inspected = await docker("inspect", hostname)
        if not inspected.ok:
            raise GitError(f"cannot inspect the task container: {inspected.output.strip()}")
        info = json.loads(inspected.stdout)[0]
        config, host = info["Config"], info["HostConfig"]
        args = ["run", "-d", "--label", f"{self.LABEL}={hostname}"]
        if host.get("NanoCpus"):
            args += ["--cpus", str(host["NanoCpus"] / 1e9)]
        if host.get("Memory"):
            args += ["--memory", str(host["Memory"])]
        networks = list(info["NetworkSettings"]["Networks"])
        args += ["--network", networks[0] if networks else host["NetworkMode"]]
        entrypoint = config.get("Entrypoint") or []
        command = [*entrypoint[1:], *(config.get("Cmd") or [])]
        if entrypoint:
            args += ["--entrypoint", entrypoint[0]]
        for variable in config.get("Env") or []:
            args += ["-e", variable]
        environments = {}
        for name in names:
            started = await docker(*args, info["Image"], *command)
            if not started.ok:
                raise GitError(f"cannot start a worker container: {started.output.strip()}")
            self.containers.append(started.stdout.strip())
            environments[name] = DockerContainer(self.containers[-1])
        return environments

    async def close(self) -> None:
        if self.containers:
            await docker("rm", "-f", "-v", *self.containers)
            self.containers = []


class SeparateGitWorkspace(GitWorkspace):
    def __init__(self, *args, peers: dict, **kwargs):
        super().__init__(*args, **kwargs)
        self.peers = peers
        self.repos: dict[str, str] = {}
        self.baseline = ""

    async def _peer(self, name: str, command: str) -> str:
        result = await self.peers[name].exec(command, cwd="/", timeout=300)
        if not result.ok:
            raise GitError(f"{name}: {command}\n{result.output.strip()}")
        return result.stdout.strip()

    async def _transfer(self, source, source_git: str, target, directory: str, spec: str) -> str:
        """Bundle `spec` in one environment and place it in another. Returns its path there."""
        name = f"transfer-{uuid.uuid4().hex[:8]}.bundle"
        made = posixpath.join(source_git, name)
        command = f"{git_at(source_git)} bundle create -q {q(made)} {spec}"
        result = await source.exec(command, cwd="/", timeout=300)
        if not result.ok:
            raise GitError(f"git bundle failed: {result.output.strip()}")
        landed = posixpath.join(directory, name)
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary) / name
            await source.get_file(made, local)
            await target.put_file(local, landed)
        await source.exec(f"rm -f -- {q(made)}", cwd="/", timeout=60)
        return landed

    async def setup(self, workers: list[str]) -> None:
        await super().setup([])
        self.baseline = self.main
        for name in workers:
            environment = self.peers[name]
            home = getattr(environment, "state_dir", self.root)
            worktree = posixpath.join(home, name)
            repo = posixpath.join(worktree, ".git")
            await self._peer(name, f"mkdir -p {q(worktree)} && git init -q {q(worktree)}")
            bundle = await self._transfer(self.env, self.repo, environment, worktree, "main")
            git = f"git -C {q(worktree)}"
            await self._peer(
                name,
                f"{git} config user.name swarm && {git} config user.email swarm@localhost && "
                f"{git} fetch -q {q(bundle)} main && "
                f"{git} update-ref refs/heads/main FETCH_HEAD && "
                f"{git} checkout -q -b {q(name)} main && rm -f -- {q(bundle)}",
            )
            self.worktrees[name], self.repos[name] = worktree, repo

    async def _fetch_branch(self, author: str) -> None:
        """Bring the author's branch into the central repository (a push)."""
        head = await self._peer(author, f"git -C {q(self.worktrees[author])} rev-parse {q(author)}")
        ref = f"refs/heads/{author}"
        if head == self.baseline:
            await self._checked(self._git(f"update-ref {q(ref)} {head}"))
            return
        bundle = await self._transfer(
            self.peers[author], self.repos[author], self.env, self.root,
            f"{self.baseline}..{q(ref)}",
        )
        await self._checked(self._git(f"fetch -q {q(bundle)} +{q(ref)}:{q(ref)}"))
        await self._run(f"rm -f -- {q(bundle)}")

    async def _publish_main(self) -> None:
        """Move every worker's local `main` ref. Their files are not touched. A worker
        that cannot be updated does not undo the merge or block its peers.
        """
        for name, worktree in self.worktrees.items():
            try:
                bundle = await self._transfer(
                    self.env, self.repo, self.peers[name], posixpath.dirname(worktree),
                    f"{self.baseline}..main",
                )
                git = f"git -C {q(worktree)}"
                await self._peer(
                    name,
                    f"{git} fetch -q {q(bundle)} main && "
                    f"{git} update-ref refs/heads/main FETCH_HEAD && rm -f -- {q(bundle)}",
                )
            except (GitError, OSError) as error:
                self.log.log("publish_failed", worker=name, error=str(error))

    async def open_pr(self, author: str, title: str) -> PullRequest:
        await self._fetch_branch(author)
        return await super().open_pr(author, title)

    async def _integrate(self, author: str, title: str) -> MergeResult:
        # Runs under the merge lock, so a peer told that it is stale already has the new main.
        result = await super()._integrate(author, title)
        if result.accepted:
            await self._publish_main()
        return result
