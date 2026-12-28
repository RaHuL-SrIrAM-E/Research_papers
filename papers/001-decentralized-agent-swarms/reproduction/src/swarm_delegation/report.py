"""Summaries per condition and paired tests between conditions."""

from collections import defaultdict
from itertools import combinations
from statistics import mean, stdev
from typing import Any

from .metrics import sign_flip_test


def latest_completed(results: list[dict]) -> list[dict]:
    chosen = {
        (r["condition"], r["task"], r["round"]): r for r in results if r["status"] == "completed"
    }
    return list(chosen.values())


def _share(rows: list[dict], part: str, whole: str) -> tuple[int, int]:
    work = [r.get("judged") or {} for r in rows]
    if work and all(part in w for w in work):
        return sum(w[part] for w in work), sum(w[whole] for w in work)
    return (
        sum(r["duplicate_work"][part + "_proxy"] or 0 for r in rows),
        sum(r["duplicate_work"][whole] or 0 for r in rows),
    )


def summarise(results: list[dict]) -> dict[str, dict[str, Any]]:
    groups = defaultdict(list)
    for r in latest_completed(results):
        groups[r["condition"]].append(r)
    summary = {}
    for name, rows in sorted(groups.items()):
        rounds = defaultdict(list)
        for r in rows:
            rounds[r["round"]].append(r)
        success = [mean(bool(r["success"]) for r in v) for v in rounds.values()]
        tokens = [mean(r["usage"]["total_tokens"] for r in v) for v in rounds.values()]
        votes = [r for r in rows if r["stop_reason"] == "vote"]
        summary[name] = {
            "runs": len(rows),
            "judged": all(r.get("judged") for r in rows),
            "success_mean": mean(success),
            "success_std_over_rounds": stdev(success) if len(success) > 1 else None,
            "tokens_per_run_mean": mean(tokens),
            "tokens_std_over_rounds": stdev(tokens) if len(tokens) > 1 else None,
            "cost_usd": sum(r["usage"]["cost_usd"] for r in rows),
            "ended_by_vote": len(votes),
            "vote_ended_and_failed": sum(not r["success"] for r in votes),
            "duplicate_prs": _share(rows, "duplicate_prs", "prs"),
            "racing_claims": _share(rows, "racing_claims", "claims"),
        }
    return summary


def paired_tests(results: list[dict], *, draws: int = 50_000) -> list[dict[str, Any]]:
    """Sum each task's rounds per condition, using only rounds both conditions finished."""
    table: dict[str, dict] = defaultdict(dict)
    for r in latest_completed(results):
        table[r["condition"]][(r["task"], r["round"])] = r
    tests = []
    for a, b in combinations(sorted(table), 2):
        shared = sorted(set(table[a]) & set(table[b]))
        if not shared:
            continue
        tasks = sorted({task for task, _ in shared})
        row: dict[str, Any] = {"a": a, "b": b, "tasks": len(tasks), "pairs": len(shared)}
        for metric, value in [
            ("success", lambda r: float(bool(r["success"]))),
            ("tokens", lambda r: float(r["usage"]["total_tokens"])),
        ]:
            sums = [
                [sum(value(table[c][k]) for k in shared if k[0] == t) for t in tasks]
                for c in (a, b)
            ]
            row[f"{metric}_p"] = sign_flip_test(*sums, draws=draws)
        tests.append(row)
    return tests


def render(results: list[dict]) -> str:
    summary = summarise(results)
    errors = sum(r["status"] != "completed" for r in results)
    lines = [f"{len(results)} run records, {errors} with errors (excluded below)", ""]
    for name, s in summary.items():
        label = "judged" if s["judged"] else "proxy, NOT the paper's judged metric"
        lines += [
            f"## {name}",
            f"runs {s['runs']} | success {s['success_mean']:.1%} | "
            f"tokens/run {s['tokens_per_run_mean'] / 1e6:.2f}M | cost ${s['cost_usd']:.2f}",
            f"ended by vote {s['ended_by_vote']} (of which failed: {s['vote_ended_and_failed']})",
            "duplicate PRs {0}/{1}, racing claims {2}/{3} ({label})".format(
                *s["duplicate_prs"], *s["racing_claims"], label=label
            ),
            "",
        ]
    for t in paired_tests(results):
        lines.append(
            f"{t['a']} vs {t['b']}: {t['tasks']} tasks, sign-flip p(success)={t['success_p']:.3f}, "
            f"p(tokens)={t['tokens_p']:.3f}"
        )
    return "\n".join(lines)
