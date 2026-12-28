"""Judged duplicate PRs and racing claims (App. J.3), run after the experiment."""

import json
from pathlib import Path

from .accounting import call_cost
from .config import Pricing
from .llm import LLMClient
from .metrics import judge_pairs


def read_events(run_dir: Path) -> list[dict]:
    path = run_dir / "artifacts" / "events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


async def judge_run(client: LLMClient, run_dir: Path, pricing: Pricing | None) -> dict:
    events = read_events(run_dir)
    claims = [e for e in events if e["kind"] == "claim"]
    prs = sorted({e["id"]: e for e in events if e["kind"] == "pr"}.items())
    claim_items = [
        {"id": e["id"], "author": e["worker"],
         "text": f"{e['text']} (deliverables: {', '.join(e['deliverables'])})"}
        for e in claims
    ]
    pr_items = [
        {"id": i, "author": e["author"], "text": f"{e['title']}\n{e['diff']}"} for i, e in prs
    ]
    same_claims, claim_usage = await judge_pairs(client, "claim", claim_items)
    same_prs, pr_usage = await judge_pairs(client, "pr", pr_items)
    known = {e["id"]: set(e["known"]) for e in claims}
    racing = sum(not (set(earlier) & known[i]) for i, earlier in same_claims.items())
    return {
        "claims": len(claims),
        "racing_claims": racing,
        "prs": len(prs),
        "duplicate_prs": len(same_prs),
        "judge_cost_usd": sum(call_cost(u, pricing) or 0.0 for u in claim_usage + pr_usage),
    }
