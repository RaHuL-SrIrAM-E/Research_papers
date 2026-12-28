"""Coordination repository, private worktrees and serialized fast-forward merges.

The repository is kept outside the task directory, so a task's own .git is never
touched. The task directory is the work tree of `main`: a merge updates the files
that the benchmark grades.
"""

import asyncio
import hashlib
import posixpath
import uuid
from dataclasses import asdict, dataclass

from .coordination import CoordinationError, normalise
from .env import Environment, ExecResult, q
from .events import EventLog
from .verification import NoVerification, Verifier


class GitError(RuntimeError):
    pass


@dataclass
class PullRequest:
    id: int
    author: str
    title: str
    head: str
    status: str = "open"  # open or merged
    files: tuple[str, ...] = ()
    content_hash: str = ""
    comments: tuple[str, ...] = ()


@dataclass(frozen=True)
class MergeResult:
    accepted: bool
    reason: str
    pr: PullRequest | None = None
    commit: str | None = None
    verification: str = "not_run"


class GitWorkspace:
    def __init__(
        self,
        env: Environment,
        workdir: str,
        state_dir: str,
        log: EventLog,
        *,
        verifier: Verifier | None = None,
        max_file_mb: int = 20,
    ):
        if posixpath.normpath(workdir) == "/":
            raise GitError("refusing to use / as the task directory")
        self.env, self.workdir, self.log = env, workdir, log
        self.root = posixpath.join(state_dir, uuid.uuid4().hex[:8])
        self.repo = posixpath.join(self.root, "repo.git")
        self.verifier = verifier or NoVerification()
        self.max_file_mb = max_file_mb
        self.worktrees: dict[str, str] = {}
        self.prs: list[PullRequest] = []
        self.lock = asyncio.Lock()
        self.main = ""

    async def _run(self, command: str, cwd: str | None = None) -> ExecResult:
        return await self.env.exec(command, cwd=cwd or "/", timeout=300)

    async def _checked(self, command: str, cwd: str | None = None) -> str:
        result = await self._run(command, cwd)
        if not result.ok:
            raise GitError(f"{command}\n{result.output.strip()}")
        return result.stdout.strip()

    def _git(self, args: str) -> str:
        return f"git -c safe.directory='*' --git-dir={q(self.repo)} {args}"

    def _main_git(self, args: str) -> str:
        return self._git(f"--work-tree={q(self.workdir)} {args}")

    async def setup(self, workers: list[str]) -> None:
        r, w = q(self.repo), q(self.workdir)
        await self._checked(f"mkdir -p {r} {w} && git init -q --bare {r}")
        await self._checked(self._git("symbolic-ref HEAD refs/heads/main"))
        for key, value in [("user.name", "swarm"), ("user.email", "swarm@localhost")]:
            await self._checked(self._git(f"config {key} {value}"))
        # Nested repositories and very large files stay out of the snapshot.
        exclude = q(posixpath.join(self.repo, "info", "exclude"))
        await self._checked(
            f"cd {w} && {{ find . -mindepth 2 -name .git -prune | sed 's|^\\./|/|;s|/\\.git$|/|';"
            f" find . -type f -size +{self.max_file_mb * 1024}k -not -path '*/.git/*'"
            f" | sed 's|^\\./|/|'; }} >> {exclude}"
        )
        await self._checked(self._main_git("add -A"), self.workdir)
        await self._checked(self._main_git("commit -q --allow-empty -m baseline"), self.workdir)
        self.main = await self._checked(self._git("rev-parse main"))
        for name in workers:
            path = posixpath.join(self.root, name)
            await self._checked(self._git(f"worktree add -q -b {q(name)} {q(path)} main"))
            self.worktrees[name] = path

    async def changed_files(self, base: str, head: str) -> tuple[str, ...]:
        out = await self._checked(self._git(f"diff --name-only {base}...{head}"))
        return tuple(out.splitlines())

    async def open_pr(self, author: str, title: str) -> PullRequest:
        head = await self._checked(self._git(f"rev-parse {q(author)}"))
        files = await self.changed_files("main", head)
        if not files:
            raise CoordinationError("nothing to submit: commit your changes first")
        diff = await self._checked(self._git(f"diff main...{head}"))
        added = "\n".join(
            line for line in diff.splitlines() if line[:1] == "+" and not line.startswith("+++ ")
        )
        digest = hashlib.sha256(added.encode()).hexdigest() if added else ""
        pr = next((p for p in self.prs if p.author == author and p.status == "open"), None)
        if pr is None:
            pr = PullRequest(len(self.prs) + 1, author, title, head)
            self.prs.append(pr)
        pr.title, pr.head, pr.files, pr.content_hash = title or pr.title, head, files, digest
        self.log.log("pr", **asdict(pr), diff=diff[:20_000])
        return pr

    async def diff(self, pr_id: int) -> str:
        pr = self.get(pr_id)
        base = "main" if pr.status == "open" else f"{pr.head}~1"
        return await self._checked(self._git(f"diff {base}...{pr.head}"))

    def get(self, pr_id: int) -> PullRequest:
        for pr in self.prs:
            if pr.id == pr_id:
                return pr
        raise CoordinationError(f"no PR #{pr_id}")

    async def integrate(
        self, author: str, title: str, owners: dict[str, str] | None = None
    ) -> MergeResult:
        async with self.lock:  # merges are serialized (App. A)
            result = await self._integrate(author, title)
        violations = []
        if result.accepted and owners:
            for name in result.pr.files:
                owner = owners.get(normalise(name)) or owners.get(
                    normalise(posixpath.join(self.workdir, name))
                )
                if owner and owner != author:
                    violations.append({"file": name, "owner": owner})
        self.log.log(
            "merge" if result.accepted else "merge_rejected",
            worker=author,
            reason=result.reason,
            pr=result.pr.id if result.pr else None,
            commit=result.commit,
            verification=result.verification,
            ownership_violations=violations,
        )
        return result

    async def _integrate(self, author: str, title: str) -> MergeResult:
        current = await self._checked(self._git("rev-parse main"))
        if current != self.main:
            self.log.log("main_changed_outside_harness", expected=self.main, found=current)
            self.main = current
        try:
            pr = await self.open_pr(author, title)  # the harness opens the PR if needed
        except CoordinationError as error:
            return MergeResult(False, str(error))
        ancestor = await self._run(self._git(f"merge-base --is-ancestor main {pr.head}"))
        if not ancestor.ok:
            return MergeResult(
                False, "stale: main has advanced. Run `git merge main`, resolve, commit, retry", pr
            )
        checkout = posixpath.join(self.root, "verify")
        await self._checked(self._git(f"worktree add -q --detach {q(checkout)} {pr.head}"))
        try:
            check = await self.verifier.verify(self.env, checkout)
        finally:
            await self._run(self._git(f"worktree remove --force {q(checkout)}"))
        if not check.passed:
            reason = f"verification failed:\n{check.output}"
            return MergeResult(False, reason, pr, verification=check.status)
        merged = await self._run(self._main_git(f"merge -q --ff-only {pr.head}"), self.workdir)
        if not merged.ok:
            reason = f"could not update the task directory:\n{merged.output.strip()}"
            return MergeResult(False, reason, pr, verification=check.status)
        self.main, pr.status = pr.head, "merged"
        return MergeResult(True, "merged", pr, pr.head, check.status)

    async def uncommitted(self) -> list[str]:
        """Changes written straight into the task directory, outside any merge."""
        out = await self._checked(self._main_git("status --porcelain"), self.workdir)
        return out.splitlines()
