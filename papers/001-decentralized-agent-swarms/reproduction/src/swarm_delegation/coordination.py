"""Board, messages, claims, votes, and what each worker has been told."""

import asyncio
import posixpath
import time
from dataclasses import asdict, dataclass, field, replace

from .events import EventLog

BOARD_TYPES = ("claim", "fact", "observed", "failure", "patch_summary", "progress")


class CoordinationError(ValueError):
    """Returned to the agent as a tool error."""


@dataclass(frozen=True)
class Update:
    kind: str  # "dm", "board" or "pr"
    sender: str
    text: str
    claim_id: int | None = None
    channel: str = ""  # for metrics: direct, broadcast, board, pr_comment or pr (harness notice)
    ref: int = 0  # set when queued
    queued_at: float = 0.0


@dataclass(frozen=True)
class BoardEntry:
    id: int
    author: str
    type: str
    text: str
    deliverables: tuple[str, ...] = ()

    def render(self) -> str:
        about = f" [{', '.join(self.deliverables)}]" if self.deliverables else ""
        return f"#{self.id} {self.author} {self.type}{about}: {self.text}"


@dataclass(frozen=True)
class Claim:
    id: int  # Board entry id
    worker: str
    deliverables: tuple[str, ...]
    text: str
    known: tuple[int, ...]  # claims that had reached this worker when it issued this one


def normalise(path: str) -> str:
    return posixpath.normpath(path.strip()).lstrip("/")


@dataclass
class Inbox:
    pending: list[Update] = field(default_factory=list)
    known_claims: set[int] = field(default_factory=set)
    arrived: asyncio.Event = field(default_factory=asyncio.Event)


class Hub:
    """In-process stand-in for Mattermost and the Board service."""

    def __init__(
        self,
        workers: list[str],
        log: EventLog,
        *,
        board_view_limit: int = 30,
    ):
        self.workers, self.log, self.limit = workers, log, board_view_limit
        self.board: list[BoardEntry] = []
        self.claims: list[Claim] = []
        self.owners: dict[str, str] = {}
        self.inboxes = {w: Inbox() for w in workers}
        self.messages: list[tuple[str, str, str]] = []
        self._sent = 0

    def _push(self, to: str, update: Update) -> None:
        self._sent += 1
        channel = update.channel or update.kind
        update = replace(update, channel=channel, ref=self._sent, queued_at=time.monotonic())
        self.log.log(
            "queued", ref=update.ref, to=to, sender=update.sender, channel=channel,
            chars=len(update.text),
        )
        self.inboxes[to].pending.append(update)
        self.inboxes[to].arrived.set()

    def notify_others(self, sender: str, update: Update) -> None:
        for worker in self.workers:
            if worker != sender:
                self._push(worker, update)

    def post(
        self,
        author: str,
        type: str,
        text: str,
        deliverables: tuple[str, ...] = (),
        known: set[int] | None = None,
    ) -> BoardEntry:
        if type not in BOARD_TYPES:
            raise CoordinationError(f"type must be one of {', '.join(BOARD_TYPES)}")
        if not text.strip():
            raise CoordinationError("text must not be empty")
        paths = tuple(dict.fromkeys(normalise(d) for d in deliverables if d.strip()))
        if type == "claim" and not paths:
            raise CoordinationError("a claim must name at least one deliverable")
        entry = BoardEntry(len(self.board) + 1, author, type, text, paths)
        self.board.append(entry)
        claim_id = None
        if type == "claim":
            claim_id = entry.id
            claim = Claim(entry.id, author, paths, text, tuple(sorted(known or ())))
            self.claims.append(claim)
            for path in paths:
                self.owners.setdefault(path, author)  # first claim owns it (rule O)
            self.log.log("claim", **asdict(claim))
        self.log.log("board", **asdict(entry))
        self.notify_others(author, Update("board", author, entry.render(), claim_id))
        return entry

    def read_board(self, reader: str, limit: int | None = None, pattern: str = "") -> str:
        matches = [e for e in self.board if pattern.lower() in e.render().lower()]
        shown = matches[-min(limit or self.limit, self.limit) :]
        inbox = self.inboxes[reader]
        inbox.known_claims.update(e.id for e in shown if e.type == "claim")
        ids = {e.id for e in shown}
        read = [
            u for u in inbox.pending if u.kind == "board" and int(u.text[1:].split()[0]) in ids
        ]
        inbox.pending = [u for u in inbox.pending if u not in read]
        self._delivered(reader, read, "board_read")
        return "\n".join(e.render() for e in shown) or "(no entries)"

    def send(self, sender: str, recipient: str | None, text: str) -> None:
        if recipient is not None and (recipient not in self.workers or recipient == sender):
            others = ", ".join(w for w in self.workers if w != sender)
            raise CoordinationError(f"recipient must be one of: {others}")
        if not text.strip():
            raise CoordinationError("text must not be empty")
        for to in [recipient] if recipient else [w for w in self.workers if w != sender]:
            self.messages.append((sender, to, text))
            channel = "direct" if recipient else "broadcast"
            self._push(to, Update("dm", sender, text, channel=channel))
        self.log.log("message", sender=sender, recipient=recipient or "*", text=text)

    def _delivered(self, worker: str, updates: list[Update], how: str) -> None:
        if not updates:
            return
        now = time.monotonic()
        items = [
            {
                "ref": u.ref,
                "channel": u.channel,
                "sender": u.sender,
                "chars": len(u.text),
                "latency": now - u.queued_at,
            }
            for u in updates
        ]
        self.log.log("delivery", worker=worker, how=how, count=len(items), items=items)

    def deliver(self, worker: str, *, kinds: tuple[str, ...] | None = None) -> str:
        """Hand over pending updates, direct messages first. Returns "" if none."""
        inbox = self.inboxes[worker]
        take = [u for u in inbox.pending if kinds is None or u.kind in kinds]
        if not take:
            return ""
        inbox.pending = [u for u in inbox.pending if u not in take]
        if not inbox.pending:
            inbox.arrived.clear()
        board = [u for u in take if u.kind == "board"][-self.limit :]
        dms = [u for u in take if u.kind == "dm"]
        prs = [u for u in take if u.kind == "pr"]
        for u in board:
            if u.claim_id:
                inbox.known_claims.add(u.claim_id)
        for u in dms:  # any DM from a claimant makes their earlier claims known
            inbox.known_claims.update(c.id for c in self.claims if c.worker == u.sender)
        lines = [f"DM from {u.sender}: {u.text}" for u in dms]
        lines += [f"Board {u.text}" for u in board]
        lines += [f"PR: {u.text}" for u in prs]
        self._delivered(worker, dms + board + prs, "push")
        return "\n".join(lines)


class VoteTracker:
    """Completion voting (rule V, Table 10)."""

    def __init__(self, log: EventLog):
        self.log = log
        self.commit: str | None = None  # main after the latest integration
        self.votes: set[str] = set()

    def integrated(self, commit: str) -> None:
        if self.votes:
            self.log.log("votes_reset", commit=commit, votes=sorted(self.votes))
        self.commit, self.votes = commit, set()

    def vote(self, worker: str) -> None:
        if self.commit is None:
            raise CoordinationError("refused: main has no integrated contribution yet")
        self.votes.add(worker)
        self.log.log("vote", worker=worker, commit=self.commit)

    def passed(self, active: set[str]) -> bool:
        return bool(active) and self.commit is not None and active <= self.votes
