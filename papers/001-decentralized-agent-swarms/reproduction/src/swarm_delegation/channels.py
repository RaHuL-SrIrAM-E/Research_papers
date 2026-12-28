"""The three channels SimSwarm agents can use (§2.1, Algorithm 1).

The paper ablates the nested sets PR-only, PR + Board and Full. Broadcast is part
of the Direct channel, not a channel of its own. Each channel contributes tools
and prompt text; a disabled channel has neither, so it can deliver nothing.
"""

from dataclasses import dataclass

PR, BOARD, DIRECT = "pr", "board", "direct"


@dataclass(frozen=True)
class Channel:
    name: str
    tools: tuple[str, ...]
    description: str  # completes "Coordinate through ..."


# `integrate` is how work reaches main, so it belongs to the PR channel, which is always on.
CHANNELS = {
    BOARD: Channel(BOARD, ("board_post", "board_read"), "the Board (`board_post`, `board_read`)"),
    DIRECT: Channel(
        DIRECT,
        ("send_direct", "send_broadcast"),
        "direct messages (`send_direct`, `send_broadcast`)",
    ),
    PR: Channel(
        PR,
        ("pr_list", "pr_read", "pr_comment", "pr_open", "integrate"),
        "pull requests (`pr_list`, `pr_read`, `pr_comment`, `pr_open`)",
    ),
}
ALL_CHANNELS = (PR, BOARD, DIRECT)


def tool_names(channels: tuple[str, ...]) -> set[str]:
    return {tool for name in channels for tool in CHANNELS[name].tools}


def coordination_text(channels: tuple[str, ...]) -> str:
    parts = [CHANNELS[c].description for c in CHANNELS if c in channels]
    joined = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    text = f"Coordinate through {joined}. "
    if BOARD in channels:
        text += (
            "Before starting on something, post a claim naming each deliverable "
            "(an output file, a module or a fix). "
        )
    return text + "Share findings that help your peers. Updates from peers appear in your context."
