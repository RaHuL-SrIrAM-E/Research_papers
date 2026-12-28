"""Duplicate work (App. J.3), success statistics (App. J.4) and reporting.

The paper uses an LLM judge for duplicate PRs and overlapping claims. The
`*_proxy` numbers here are deterministic stand-ins; `judge_pairs` is the judged
version, run separately because it costs money.
"""

import json
import random
from collections.abc import Sequence

from .coordination import Claim
from .llm import LLMClient, LLMRequest, message


def duplicate_prs(pr_events: list[dict]) -> tuple[int, int]:
    """(duplicates, total). Proxy: identical added lines by a different author."""
    latest = {e["id"]: e for e in pr_events}
    first_author: dict[str, str] = {}
    duplicates = 0
    for _, pr in sorted(latest.items()):
        digest = pr.get("content_hash")
        if digest and first_author.setdefault(digest, pr["author"]) != pr["author"]:
            duplicates += 1
    return duplicates, len(latest)


def is_racing(claim: Claim, repeated: list[Claim]) -> bool:
    return bool(repeated) and not any(c.id in claim.known for c in repeated)


def racing_claims(claims: list[Claim]) -> tuple[int, int]:
    """(racing, total). Proxy: "same work" means a shared deliverable path."""
    racing = 0
    for index, claim in enumerate(claims):
        repeated = [
            c
            for c in claims[:index]
            if c.worker != claim.worker and set(c.deliverables) & set(claim.deliverables)
        ]
        racing += is_racing(claim, repeated)
    return racing, len(claims)


JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"same": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["same", "reason"],
    "additionalProperties": False,
}
JUDGE_PROMPTS = {
    "claim": "Two agents on one task posted these claims. Do they cover the same work?",
    "pr": "Two pull requests from one task follow. Do they add the same new content?",
}


async def judge_pairs(
    client: LLMClient, kind: str, items: list[dict]
) -> tuple[dict[int, list[int]], list]:
    """For each item, ids of earlier items by other authors that the judge calls the same.
    Each item has "id", "author" and "text". Returns the matches and the usage of each call.
    """
    matches: dict[int, list[int]] = {}
    usages = []
    for index, later in enumerate(items):
        for earlier in items[:index]:
            if earlier["author"] == later["author"]:
                continue
            text = f"FIRST:\n{earlier['text']}\n\nSECOND:\n{later['text']}"
            response = await client.complete(
                LLMRequest(JUDGE_PROMPTS[kind], [message("user", text)],
                           response_schema=JUDGE_SCHEMA)
            )
            usages.append(response.usage)
            verdict = json.loads(response.text)
            if not isinstance(verdict.get("same"), bool):
                raise ValueError(f"judge returned no boolean verdict: {response.text}")
            if verdict["same"]:
                matches.setdefault(later["id"], []).append(earlier["id"])
    return matches, usages


def sign_flip_test(
    a: Sequence[float], b: Sequence[float], *, draws: int = 50_000, seed: int = 0
) -> float:
    """Two-sided paired sign-flip test over tasks (App. J.4). a[i] and b[i] are the
    sums over rounds for task i.
    """
    if len(a) != len(b) or not a:
        raise ValueError("need two equally long, non-empty samples")
    differences = [x - y for x, y in zip(a, b, strict=True)]
    observed = abs(sum(differences)) - 1e-12
    rng = random.Random(seed)
    hits = sum(
        abs(sum(d if rng.random() < 0.5 else -d for d in differences)) >= observed
        for _ in range(draws)
    )
    return hits / draws
