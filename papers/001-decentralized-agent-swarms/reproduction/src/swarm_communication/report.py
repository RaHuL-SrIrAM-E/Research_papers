"""Per-condition summary and comparisons against Full at the same swarm size."""

import json
from pathlib import Path
from statistics import mean
from typing import Any

from swarm_delegation.config import ExperimentConfig
from swarm_delegation.experiment import load_results, write_json
from swarm_delegation.report import latest_completed, paired_tests, summarise

from .metrics import LIMITATIONS, compute, read_events
from .study import channel_label


def attach_metrics(paper_dir: Path, experiment: str) -> list[dict[str, Any]]:
    """Store communication metrics in each run record that lacks them."""
    results = load_results(paper_dir, experiment)
    for result in results:
        events = Path(result["path"]) / "artifacts" / "events.jsonl"
        if "communication" not in result and events.exists():
            result["communication"] = compute(read_events(events))
            stored = {k: v for k, v in result.items() if k != "path"}
            write_json(Path(result["path"]) / "result.json", stored)
    return results


def behaviour(rows: list[dict]) -> dict[str, float | None]:
    measured = [r["communication"] for r in rows if "communication" in r]
    if not measured:
        return {}

    def average(value) -> float | None:
        values = [v for v in map(value, measured) if v is not None]
        return mean(values) if values else None

    return {
        **{f"sent_{k}": average(lambda m, k=k: m["sent"][k]) for k in measured[0]["sent"]},
        "copies_delivered": average(lambda m: sum(m["copies_delivered"].values())),
        "copies_undelivered": average(lambda m: sum(m["copies_undelivered"].values())),
        "est_tokens_written": average(lambda m: m["estimated_tokens_written"]),
        "est_tokens_delivered": average(lambda m: m["estimated_tokens_delivered"]),
        "delivery_latency_sec": average(lambda m: m["delivery_latency_sec"]["mean"]),
        "duplicate_messages": average(lambda m: m["duplicate_messages"]),
        "peer_mentioned_claims": average(lambda m: m["peer_mentioned_claims"]),
        "artifact_relays": average(lambda m: m["artifact_relays"]),
        "share_with_direct_message": average(lambda m: float(m["has_direct_message"])),
        "share_with_reciprocal_pair": average(lambda m: float(m["has_reciprocal_pair"])),
        "share_with_cross_author_pr_comment": average(
            lambda m: float(m["has_cross_author_pr_comment"])
        ),
    }


def analyse(config: ExperimentConfig, results: list[dict]) -> dict[str, Any]:
    conditions = {c.name: c for c in config.conditions}
    results = [r for r in results if r["condition"] in conditions]
    summary = summarise(results)
    done = latest_completed(results)
    for name, row in summary.items():
        rows = [r for r in done if r["condition"] == name]
        row["n_agents"] = conditions[name].n_agents
        row["channels"] = channel_label(conditions[name].channels)
        row["adjusted_time_sec_mean"] = mean(r["adjusted_time_sec"] or 0 for r in rows)
        row["behaviour"] = behaviour(rows)
    comparisons = []
    full = {s["n_agents"]: n for n, s in summary.items() if s["channels"] == "Full"}
    for name, row in summary.items():
        reference = full.get(row["n_agents"])
        if not reference or name == reference:
            continue
        pair = [r for r in results if r["condition"] in (name, reference)]
        tests = paired_tests(pair)
        comparisons.append(
            {
                "condition": name,
                "against": reference,
                "gain_over_full_pp": 100
                * (row["success_mean"] - summary[reference]["success_mean"]),
                "success_p": tests[0]["success_p"] if tests else None,
                "tokens_p": tests[0]["tokens_p"] if tests else None,
                "tasks": tests[0]["tasks"] if tests else 0,
            }
        )
    errors = sum(r["status"] != "completed" for r in results)
    return {
        "runs": len(results),
        "errors": errors,
        "conditions": summary,
        "comparisons": comparisons,
        "limitations": list(LIMITATIONS),
    }


def render(analysis: dict[str, Any]) -> str:
    lines = [f"{analysis['runs']} run records, {analysis['errors']} with errors (excluded)", ""]
    ordered = sorted(analysis["conditions"].items(), key=lambda i: (i[1]["n_agents"], i[0]))
    for name, s in ordered:
        lines += [
            f"## {name}: {s['channels']}, n={s['n_agents']}",
            f"runs {s['runs']} | success {s['success_mean']:.1%} | tokens/run "
            f"{s['tokens_per_run_mean'] / 1e6:.2f}M | adjusted {s['adjusted_time_sec_mean']:.0f}s "
            f"| cost ${s['cost_usd']:.2f}",
            "  " + json.dumps(
                {k: round(v, 2) for k, v in s["behaviour"].items() if v is not None}
            ),
            "",
        ]
    for c in analysis["comparisons"]:
        p = "n/a" if c["success_p"] is None else f"{c['success_p']:.3f}"
        lines.append(
            f"{c['condition']} - {c['against']}: {c['gain_over_full_pp']:+.1f} pp success, "
            f"sign-flip p={p} over {c['tasks']} tasks (our test; the paper reports none here)"
        )
    lines += ["", "Limitations:"] + [f"- {item}" for item in analysis["limitations"]]
    return "\n".join(lines)
