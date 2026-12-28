"""Communication behaviour of one run, from its event log.

Exact: counts, sizes in characters, delivery and latency. Approximations are named
`estimated_*` or listed in `LIMITATIONS`. "Delivered" means placed in the model's
context; whether the model used it cannot be observed.
"""

import json
import re
from collections import Counter
from pathlib import Path
from statistics import mean, median
from typing import Any

from swarm_delegation.channels import ALL_CHANNELS, tool_names

RECIPROCAL_WINDOW_SEC = 120  # App. F.1
RELAY_WINDOW_SEC = 300  # App. F.1
CHARS_PER_TOKEN = 4

LIMITATIONS = (
    "estimated_tokens_* are characters / 4, not tokenizer counts",
    "output_tokens_of_communicating_calls includes reasoning and any other tool calls made in "
    "the same reply: an upper bound",
    "re-reading delivered text on later calls is part of input tokens and is not separated",
    "tool duration measures an in-process Board and mailbox, not a networked service",
    "artifact relays match file-like names with a regular expression",
    "final_files counts the last merged PR to touch a file, not surviving lines",
)

FILE_NAME = re.compile(r"(?<![\w./-])[\w./-]*[\w-]{2}\.[A-Za-z][A-Za-z0-9]{0,7}(?![\w-])")


def read_events(path: Path) -> list[dict]:
    events = []
    for line in path.read_text().splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # cut short by a crash
    return events


def files_in(text: str) -> set[str]:
    return {m.group().removeprefix("./").lstrip("/") for m in FILE_NAME.finditer(text)}


def reciprocal_pair(directs: list[dict]) -> bool:
    return any(
        later["sender"] == first["recipient"]
        and later["recipient"] == first["sender"]
        and 0 <= later["time"] - first["time"] <= RECIPROCAL_WINDOW_SEC
        for i, first in enumerate(directs)
        for later in directs[i + 1 :]
    )


def artifact_relays(posts: list[tuple[float, str, str]]) -> int:
    """(time, author, text). A relay: a peer is first to repeat a file name in time."""
    first: dict[str, tuple[float, str]] = {}
    relayed: set[tuple[str, str]] = set()
    for time, author, text in sorted(posts):
        for name in files_in(text):
            origin = first.setdefault(name, (time, author))
            if author != origin[1] and time - origin[0] <= RELAY_WINDOW_SEC:
                relayed.add((name, author))
    return len(relayed)


def compute(events: list[dict]) -> dict[str, Any]:
    of = lambda kind: [e for e in events if e["kind"] == kind]  # noqa: E731
    workers = sorted({e["worker"] for e in of("system_prompt")})
    messages, board, comments = of("message"), of("board"), of("pr_comment")
    directs = [m for m in messages if m["recipient"] != "*"]
    broadcasts = [m for m in messages if m["recipient"] == "*"]
    prs = {e["id"]: e for e in of("pr")}

    written = [(m["sender"], "direct", m["recipient"], m["text"]) for m in directs]
    written += [(m["sender"], "broadcast", "*", m["text"]) for m in broadcasts]
    written += [(e["author"], "board", "*", e["text"]) for e in board]
    written += [(e["worker"], "pr_comment", str(e["pr"]), e["text"]) for e in comments]
    repeats = Counter((w, c, to, " ".join(t.lower().split())) for w, c, to, t in written)
    authors_of: dict[str, set[str]] = {}
    for author, _, _, text in written:
        authors_of.setdefault(" ".join(text.lower().split()), set()).add(author)

    queued = {e["ref"]: e for e in of("queued")}
    delivered = [item for e in of("delivery") for item in e["items"]]
    seen = {item["ref"] for item in delivered}
    latencies = [item["latency"] for item in delivered]
    chars_written = Counter()
    for _, channel, _, text in written:
        chars_written[channel] += len(text)

    communication_tools = tool_names(ALL_CHANNELS)
    calls = [e for e in of("tool") if e["name"] in communication_tools]
    llm = of("llm_call")
    communicating = [
        e for e in llm if any(i.get("name") in communication_tools for i in e["output"])
    ]

    last_writer: dict[str, str] = {}
    merged = Counter()
    for merge in of("merge"):
        merged[merge["worker"]] += 1
        for name in prs.get(merge["pr"], {}).get("files", []):
            last_writer[name] = merge["worker"]

    surfaces = [
        (e["time"], e["author"], f"{e['text']} {' '.join(e['deliverables'])}") for e in board
    ]
    surfaces += [(e["time"], e["worker"], e["text"]) for e in comments]
    surfaces += [(e["time"], e["author"], e["title"]) for e in of("pr")]

    return {
        "sent": {
            "direct": len(directs),
            "broadcast": len(broadcasts),
            "board": len(board),
            "pr_comment": len(comments),
            "prs_opened": len(prs),
        },
        "board_posts_by_type": dict(Counter(e["type"] for e in board)),
        "chars_written": dict(chars_written),
        "estimated_tokens_written": sum(chars_written.values()) // CHARS_PER_TOKEN,
        # one message to k peers is k queued copies
        "copies_queued": dict(Counter(e["channel"] for e in queued.values())),
        "copies_delivered": dict(Counter(i["channel"] for i in delivered)),
        "copies_undelivered": dict(
            Counter(e["channel"] for ref, e in queued.items() if ref not in seen)
        ),
        "estimated_tokens_delivered": sum(i["chars"] for i in delivered) // CHARS_PER_TOKEN,
        "delivery_latency_sec": {
            "mean": mean(latencies) if latencies else None,
            "median": median(latencies) if latencies else None,
            "max": max(latencies) if latencies else None,
        },
        "communication_tool_calls": len(calls),
        "communication_tool_sec": sum(e["duration"] for e in calls),
        "pr_pulls": sum(e["name"] in ("pr_list", "pr_read") for e in calls),
        "output_tokens_of_communicating_calls": sum(
            e["usage"]["output_tokens"] for e in communicating
        ),
        "duplicate_messages": sum(n - 1 for n in repeats.values()),
        "texts_written_by_several_workers": sum(len(a) > 1 for a in authors_of.values()),
        # App. F.1 behaviour measures
        "has_direct_message": bool(directs),
        "has_reciprocal_pair": reciprocal_pair(directs),
        "peer_mentioned_claims": sum(
            any(re.search(rf"\b{w}\b", c["text"]) for w in workers if w != c["worker"])
            for c in of("claim")
        ),
        "artifact_relays": artifact_relays(surfaces),
        "has_cross_author_pr_comment": any(
            c["pr"] in prs and prs[c["pr"]]["author"] != c["worker"] and c["text"].strip()
            for c in comments
        ),
        "workers": {
            w: {
                "model_calls": sum(e["worker"] == w for e in llm),
                "input_tokens": sum(e["usage"]["input_tokens"] for e in llm if e["worker"] == w),
                "output_tokens": sum(e["usage"]["output_tokens"] for e in llm if e["worker"] == w),
                "written": sum(author == w for author, *_ in written),
                "received": sum(
                    e["count"] for e in of("delivery") if e["worker"] == w
                ),
                "merged_prs": merged[w],
                "final_files": sum(author == w for author in last_writer.values()),
            }
            for w in workers
        },
    }
