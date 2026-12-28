# Architecture analysis

Source: [arXiv:2612.31265v1](https://arxiv.org/abs/2612.31265v1). "p." is the PDF page. Unmarked statements
report the paper. **Ours** marks our analysis.

## Overview

A *decentralized swarm harness* wraps several coding agents that work asynchronously on one task, find and
claim work, exchange findings and contribute to a common solution, with no permanent coordinator (§2.1, p.3).
Every model runs inside the Codex CLI coding agent. Two harnesses are studied: **Agensh** (the official
harness from prior work) and **SimSwarm** (the authors' lighter reimplementation).

```
                      shared task specification
                 ┌──────────────┼──────────────┐
             Worker 1        Worker 2  ...   Worker n     each: model + Codex CLI + tools,
             branch b1       branch b2       branch bn          private branch
                 └──────────────┼──────────────┘
        Board (claims,     Direct messages      PRs and discussion
        findings)          (Mattermost)         (Gitea)
                                │
              serialized PR integration: verify → fast-forward only → update main
                                │
                        shared repository, main  ──►  graded solution
```

Redrawn from Figure 15 (p.17).

## Roles and components

**There are no fixed agent roles in the main study.** All workers are peers running the same loop. Roles
appear only in the work-delegation study (§6.2), where a standup plan assigns *builder*, *verifier*,
*environment preparer* or *standby*, and the lowest-numbered worker drafts the plan (App. J.1, p.40).

| Component | Function |
| --- | --- |
| Worker | Model in Codex CLI with its own coding tools (App. A, p.17) |
| Gitea | Shared repository and pull requests |
| Mattermost | Direct messages and broadcasts |
| Board | Shared entries: claims, plans, findings |
| Merge path | Serialized, fast-forward-only integration into `main` |
| Grader | The benchmark's own tests, applied to `main` |
| LLM judges | Offline analysis only; they do not steer the swarm (except as advisors in §5) |

## Communication

Three channels (§2.1, p.3):

| Channel | Scope | Use |
| --- | --- | --- |
| PR threads | Attached to a code submission | Contribution, review, discussion |
| Board | Whole swarm | Plans, claims, findings, updates |
| Direct messages | Two agents | Coordination and questions |

Ablations use three **nested** settings: PR-only ⊂ PR + Board ⊂ Full (PR + Board + Direct). PRs are always on.

Tool names visible in Figure 23 (p.31): `send_direct`, `send_broadcast`, `message_history`, `board_write`,
`board_read`, `board_grep`, `board_unfold`, `claim_finish`, `work_comment`, `pr_review`, `issue_create`,
`work_list`, `work_read`. Schemas are not given. Board post types seen in Figure 19b: claim, fact,
observed, failure, patch summary, progress.

**Delivery timing** matters and is described only in parts:

- By default SimSwarm delivers DMs at the start of a turn or when a coordination tool returns, not during
  shell or file operations (App. J.1, p.39).
- The harness pauses after each agent turn to receive updates (§3.1, p.4, said of the n=1 debt). At n=1 in
  the research tasks there is no pause (App. K.2, p.44).
- In the research tasks every new Board entry, merge and grade is pushed to every agent (App. K.2).

## Shared workspace and memory

"Memory" here means the Board and Git history; no other long-term memory is described.

| Mode | Execution | Git |
| --- | --- | --- |
| Shared | One task container for all workers | One private worktree and branch each |
| Separate | One container per worker | One branch each |

In both modes work reaches `main` only through PRs (§2.1). Agensh always isolates workers, so workspace mode
is varied only in SimSwarm.

**Ours:** "shared workspace" does not mean workers edit one checkout. What is shared is the container: its
file system outside the worktrees, processes, installed packages and CPU. §6.1 does not isolate which of
these produces the effect.

Board limits: Agensh uses message-length caps, claim expiry, deduplication, patch replacement and
per-agent read cursors. SimSwarm replaces these with a bounded view of recent entries (p.3).

## Agensh versus SimSwarm

| Aspect | Agensh | SimSwarm |
| --- | --- | --- |
| Update delivery | Deterministic per-agent router sidecars batch and select | Bounded view of recent Board entries |
| Board lifecycle | Managed (caps, expiry, dedup, replacement, cursors) | Removed |
| Merging | Optimistic PR merge, retry when `main` advances | Serialized, fast-forward only; reject, pull, reconcile, resubmit |
| Workspace | Separate containers | Shared or separate |

## Task allocation and coordination

By default it is **self-selection**: a worker reads context, picks work, and posts a claim if the Board is
available (Alg. 1 line 10). No rule decides who works on what, when the task is done, or who stays active
(§6.2, p.10). With PR-only communication there are no claims.

### Ownership and stopping (§6.2, Table 10, p.48)

| Rule | Instruction to workers | Enforced by harness |
| --- | --- | --- |
| Faster DM delivery (D) | Answer direct requests before resuming | Yes: DMs also arrive when shell and file tools return, ahead of other updates |
| Ownership (O) | First Board claim on a deliverable makes that worker its only writer; others take other roles and send failing cases to the owner | **No.** Writes are not refused |
| Completion vote (V) | Vote when `main` fully meets the task and nothing distinct is left, then wait | Yes: vote tied to `main` commit; refused before any contribution; new merge resets; run ends when all active workers agree |
| Standup plan (P) | Agree one plan before anyone writes | Yes: writes, claims, commits, PRs, merges and votes refused until it closes |
| Standby (S) | Stay idle unless a peer sends a concrete DM request | Yes: worker sleeps; once woken it must vote |
| Delivery | Builders deliver only committed, merged files | No |
| Verification | Solve independently first, then compare; post a note of candidates checked | No |

`DOV` = D + O + V. `DOV+PS` = all rules.

**Standup protocol** (App. J.1, p.40):

1. Every worker inspects the task read-only.
2. The lowest-numbered worker drafts one assignment per worker: each deliverable has exactly one builder,
   each builder at most one verifier; split only independent parts; spare workers stand by. For the first
   90 s only that worker's first draft is accepted. Invalid plans are rejected.
3. Others agree or DM a concrete objection. Anyone may propose a revision (after sending a DM), which resets
   agreement. The plan closes when all active workers agree, or the latest proposal is adopted 120 s after
   the first.
4. The harness publishes each assignment as that worker's claim.

## Integrating contributions

Each worker opens or updates a PR. If `main` has moved, the merge is refused; the worker pulls `main`,
reconciles and resubmits. A verified PR head lands by fast-forward. `main` is what gets graded. The harness
also opens a PR automatically when a worker integrates its branch (Fig. 12 caption). What "verify" checks is
not specified.

## Execution lifecycle (Algorithm 1, p.18)

**Inputs:** task specification; swarm size n; model M in a coding-agent harness; adjusted horizon T; channel
set C (always containing PR); workspace mode. **Output:** `main`.

1. Create the shared repository with `main`.
2. For each worker in parallel: set up its environment and private branch.
3. While adjusted time < T: gather context (repository, PRs, Board if enabled, DMs if enabled) → select and
   claim work → implement and verify → share findings → open or update a PR → reconcile if needed →
   integrate.
4. Return `main` for evaluation.

**Stopping conditions.** Only the time limit in the main study; every run hits it (p.2). With rule V, also a
unanimous vote of active workers on the same commit. **Ours:** Algorithm 1 does not say what happens to a
worker that finishes its turn early, which affects both reward and token use (see U5 in `analysis.md`).

## Adjusted-horizon accounting (App. B, pp.18–20)

The time budget charges a fixed reference cost per LLM call instead of its measured latency.

- `C_ref(p, q) = C_prefill(p) + C_decode(p, q)` for p input and q output tokens, calibrated from serial,
  uncontended requests (Eq. 1).
- Per-call compensation: `Δ_i = L_i − C_ref(p_i, q_i) − W_i`, where L is client latency including retries and
  W is overlapping tool time (Eq. 2).
- `T_adj = max{0, T_wall − (1/n) Σ_i Δ_i}` (Eq. 3).

Tool time is charged as recorded. Prefix-cache savings are ignored. It standardises latency, not tokens or
money (p.4). Figure 17 (p.19) prints rounded costs on a 6×6 grid per model (input 8k–240k, output 512–16k).

## Communication assistance (§5, App. H.1)

- **WHEN:** after each successful tool call, GPT-6-Luna says whether to communicate; the worker decides.
- **HOW:** when a worker tries to communicate, GPT-6.1-Sol replaces the call with up to three actions, or none.
- **WHEN+HOW:** a yes from WHEN invokes HOW directly.

Both see only that worker's observable history. The two system prompts are printed (pp.29–30).
