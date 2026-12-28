"""Tool definitions and execution for one worker."""

import base64
import json
import posixpath
from dataclasses import dataclass

from .channels import tool_names
from .config import Condition, SwarmSettings
from .coordination import BOARD_TYPES, CoordinationError, Hub, Update, VoteTracker
from .env import Environment, q
from .gitrepo import GitError, GitWorkspace
from .llm import ToolSpec


def spec(name: str, description: str, required: tuple[str, ...] = (), **props: dict) -> ToolSpec:
    schema = {
        "type": "object",
        "properties": props,
        "required": list(required),
        "additionalProperties": False,
    }
    return ToolSpec(name, description, schema)


S = {"type": "string"}
INT = {"type": "integer"}
STRINGS = {"type": "array", "items": S}

LOCAL_TOOLS = (
    spec("shell", "Run a bash command in your working directory.", ("command",), command=S),
    spec("read_file", "Read a text file.", ("path",), path=S),
    spec("write_file", "Create or overwrite a text file.", ("path", "content"), path=S, content=S),
)
COORDINATION_TOOLS = (
    spec(
        "board_post",
        "Post to the shared Board. A claim must list its deliverables.",
        ("type", "text"),
        type={"type": "string", "enum": list(BOARD_TYPES)},
        text=S,
        deliverables=STRINGS,
    ),
    spec("board_read", "Read recent Board entries.", (), limit=INT, contains=S),
    spec("send_direct", "Message one peer.", ("to", "text"), to=S, text=S),
    spec("send_broadcast", "Message every peer.", ("text",), text=S),
    spec("pr_list", "List pull requests."),
    spec("pr_read", "Show a pull request's diff.", ("id",), id=INT),
    spec("pr_comment", "Comment on a pull request.", ("id", "text"), id=INT, text=S),
    spec("pr_open", "Open or update your pull request without merging.", ("title",), title=S),
    spec("integrate", "Merge your committed branch into main.", ("title",), title=S),
)
VOTE_TOOL = spec("vote_done", "Vote that the task is complete on the current main.")


def tools_for(condition: Condition) -> tuple[ToolSpec, ...]:
    tools = LOCAL_TOOLS
    if condition.coordination:
        enabled = tool_names(condition.channels)
        tools += tuple(t for t in COORDINATION_TOOLS if t.name in enabled)
    if condition.completion_voting:
        tools += (VOTE_TOOL,)
    return tools


@dataclass(frozen=True)
class ToolOutcome:
    output: str
    coordination: bool  # updates are delivered when these return
    ok: bool = True


class Toolbox:
    def __init__(
        self,
        worker: str,
        cwd: str,
        condition: Condition,
        settings: SwarmSettings,
        env: Environment,
        hub: Hub,
        git: GitWorkspace | None,
        votes: VoteTracker,
    ):
        self.worker, self.cwd, self.settings = worker, cwd, settings
        self.env, self.hub, self.git, self.votes = env, hub, git, votes
        self.specs = tools_for(condition)
        self._allowed = {t.name: t for t in self.specs}

    def _truncate(self, text: str) -> str:
        limit = self.settings.tool_output_chars
        if len(text) <= limit:
            return text
        half = limit // 2
        return f"{text[:half]}\n... {len(text) - limit} characters omitted ...\n{text[-half:]}"

    async def run(
        self, name: str, raw_arguments: str, *, known: set[int], timeout: float
    ) -> ToolOutcome:
        """Run one tool call. Every failure becomes text for the model."""
        coordination = name not in {t.name for t in LOCAL_TOOLS}
        try:
            if name not in self._allowed:
                raise CoordinationError(f"unknown tool {name!r}")
            args = json.loads(raw_arguments or "{}")
            schema = self._allowed[name].parameters
            if not isinstance(args, dict) or set(args) - set(schema["properties"]):
                raise CoordinationError(f"arguments must be among {list(schema['properties'])}")
            missing = [k for k in schema["required"] if k not in args]
            if missing:
                raise CoordinationError(f"missing arguments: {missing}")
            if name == "shell":
                coordination = str(args["command"]).lstrip().startswith("git ")
            output = await getattr(self, f"_{name}")(timeout=timeout, known=known, **args)
            return ToolOutcome(self._truncate(output), coordination)
        except (CoordinationError, GitError, ValueError, TypeError, AttributeError) as error:
            return ToolOutcome(self._truncate(f"error: {error}"), coordination, ok=False)

    async def _shell(self, command: str, timeout: float, **_) -> str:
        limit = min(timeout, self.settings.tool_timeout_sec)
        # Per-worker identity: otherwise two identical commits made in the same
        # second get one hash, and authorship is lost.
        identity = {
            f"GIT_{role}_{key}": value
            for role in ("AUTHOR", "COMMITTER")
            for key, value in (("NAME", self.worker), ("EMAIL", f"{self.worker}@swarm.local"))
        }
        result = await self.env.exec(command, cwd=self.cwd, env=identity, timeout=limit)
        return f"exit code {result.code}\n{result.output}"

    def _path(self, path: str) -> str:
        return path if path.startswith("/") else posixpath.join(self.cwd, path)

    async def _read_file(self, path: str, timeout: float, **_) -> str:
        result = await self.env.exec(f"cat -- {q(self._path(path))}", timeout=min(timeout, 60))
        if not result.ok:
            raise CoordinationError(result.output.strip())
        return result.stdout

    async def _write_file(self, path: str, content: str, timeout: float, **_) -> str:
        if len(content) > 90_000:
            raise CoordinationError("content too large; write it in parts with shell")
        target = self._path(path)
        data = base64.b64encode(content.encode()).decode()
        command = (
            f"mkdir -p -- {q(posixpath.dirname(target))} && "
            f"printf %s {q(data)} | base64 -d > {q(target)}"
        )
        result = await self.env.exec(command, timeout=min(timeout, 60))
        if not result.ok:
            raise CoordinationError(result.output.strip())
        return f"wrote {target}"

    async def _board_post(
        self, type: str, text: str, known: set[int], deliverables: list | None = None, **_
    ) -> str:
        entry = self.hub.post(self.worker, type, text, tuple(deliverables or ()), known)
        return f"posted #{entry.id}"

    async def _board_read(self, limit: int | None = None, contains: str = "", **_) -> str:
        return self.hub.read_board(self.worker, limit, contains)

    async def _send_direct(self, to: str, text: str, **_) -> str:
        self.hub.send(self.worker, to, text)
        return "sent"

    async def _send_broadcast(self, text: str, **_) -> str:
        self.hub.send(self.worker, None, text)
        return "sent"

    def _announce(self, note: str, channel: str = "pr") -> None:
        if self.settings.push_pr_updates:
            update = Update("pr", self.worker, note, channel=channel)
            self.hub.notify_others(self.worker, update)

    async def _pr_list(self, **_) -> str:
        lines = [f"#{p.id} [{p.status}] {p.author}: {p.title}" for p in self.git.prs]
        return "\n".join(lines) or "(no pull requests)"

    async def _pr_read(self, id: int, **_) -> str:
        pr = self.git.get(id)
        discussion = "\n".join(pr.comments) or "(no comments)"
        return f"Discussion:\n{discussion}\n\nDiff:\n{await self.git.diff(id)}"

    async def _pr_comment(self, id: int, text: str, **_) -> str:
        pr = self.git.get(id)
        self.hub.log.log("pr_comment", worker=self.worker, pr=id, text=text)
        pr.comments += (f"{self.worker}: {text}",)
        self._announce(f"{self.worker} commented on #{pr.id}: {text}", "pr_comment")
        return "commented"

    async def _pr_open(self, title: str, **_) -> str:
        pr = await self.git.open_pr(self.worker, title)
        note = f"#{pr.id} opened by {self.worker}: {pr.title}"
        self._announce(note)
        return f"PR #{pr.id}"

    async def _integrate(self, title: str, **_) -> str:
        result = await self.git.integrate(self.worker, title, self.hub.owners)
        if not result.accepted:
            raise CoordinationError(f"rejected: {result.reason}")
        self.votes.integrated(result.commit)
        note = f"#{result.pr.id} by {self.worker} merged into main: {result.pr.title}"
        self._announce(note)
        return f"merged PR #{result.pr.id} into main"

    async def _vote_done(self, **_) -> str:
        self.votes.vote(self.worker)
        return "vote recorded; wait for your peers"
