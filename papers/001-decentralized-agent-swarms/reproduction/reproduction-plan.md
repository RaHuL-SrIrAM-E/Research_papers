# Reproduction plan

The plan written before implementation, kept for reference. Status on 28 December 2026: the baseline, DO and
DOV conditions plus a single-agent baseline are implemented and tested offline (`../README.md`). Departures
from this plan: the TB2.1 integration runs through Harbor, not a Codex CLI pilot (step 1); DOV+PS and rules P
and S (step 8) are not implemented; "separate workspace" and channel ablations are not implemented. No pilot
or experiment has been run, so steps 10 and 11 and the pilot gate are open. Departures from the paper are in
`../deviations.md`.

## Scope

| Tier | Target | Claims | Status |
| --- | --- | --- | --- |
| **1 (recommended)** | §6.2 on 32 TB2.1 tasks: baseline, DOV, DOV+PS, GPT-6-Luna, n=4, three rounds | C8–C10 | Plan below |
| 2 | Same on NL2RepoBench 77; channel and workspace ablations on a task subset, adding SAS and n ∈ {1, 4, 8} | C1–C3, C7 | Decide after tier 1 |
| 3 | Other models, ProgramBench with Agensh, assistance, research tasks | C2, C4–C6, C11, C12 | Out of scope for now |

Why tier 1: it has the most detailed rules, the only published token counts, a fixed task set and a
statistical test, and the lowest API cost.

## Components, in implementation order

| Step | Component | Done when |
| --- | --- | --- |
| 1 | Run one TB2.1 task in Codex CLI alone on the Linux host | Official grader returns a reward |
| 2 | Model-call recording: latency, tokens, tool overlap | Every call of a run is logged |
| 3 | Adjusted-horizon clock and reference cost table | Unit tests pass against hand-worked cases |
| 4 | Git layer: repository, worktrees, PRs, serialized fast-forward merge | Concurrency test passes without models |
| 5 | Board and direct messages, with delivery at the specified points | Scripted-worker test shows correct timing |
| 6 | SimSwarm worker loop (Algorithm 1) and baseline prompts | n=4 smoke run finishes and is graded |
| 7 | Rules D, O, V | Each has a scripted-worker test |
| 8 | Rules P, S, delivery, verification | Standup protocol tests pass |
| 9 | Metrics: tokens, success, duplicate PRs, racing claims; judges | Judge agrees with hand labels on a sample |
| 10 | Pilot, then freeze prompts and settings | See gate below |
| 11 | Full runs and report | `report.md` filled in |

Code goes in `reproduction/src/`, settings in `reproduction/configs/`, runs are recorded with
`shared.experiment_tracking.start_run(track="reproduction")`, and departures in `deviations.md`.

## Required tests

Without a model, using scripted workers:

- Stale PR head is rejected; concurrent merges are serialized; `main` only fast-forwards.
- Shared mode: separate worktrees in one container. Separate mode: separate containers.
- A disabled channel has no tools and delivers nothing.
- DM delivery points differ correctly between baseline and D.
- Vote: refused before the first merge; reset by a new merge; ends the run only when all active workers agree
  on one commit; failed, stopped and sleeping standby workers do not count.
- Standup: writes refused until close; a plan omitting a worker, with two builders for a file or two verifiers
  for a builder, is rejected; 90 s drafter window; 120 s fallback.
- Adjusted time: Eqs. 2–3, including negative Δ, overlapping tools and the floor at zero.
- Racing-claim classification on constructed timelines.

## Baselines

- **Primary:** SimSwarm, shared workspace, Full communication, no delegation rules.
- **Reference:** Codex CLI alone on the same tasks. Not part of Table 11, so label it as our addition. It is
  needed later for tier 2 anyway.

## Experimental configuration (from App. J.2)

4 workers · GPT-6-Luna · medium reasoning effort · 15-minute adjusted horizon · Qwen3.8-27B reference cost ·
shared workspace · Full communication · 32 TB2.1 tasks · 3 rounds · 96 runs per configuration.

## Metrics

Task success; tokens per run; share of runs ending by vote; duplicate PRs over all PRs; racing claims over
claims; vote-ended runs that stop on a failing commit. Paired sign-flip test over tasks (50,000 draws).

## Validation criteria

The thresholds are in `analysis.md` under "Success criteria". Agree them before step 10.

**Pilot gate.** Use 4 tasks outside the final comparison if possible, or record which tasks influenced the
design. Continue only if:

- the baseline runs to the time limit and shows some duplicate work (otherwise the harness differs too much
  for the comparison to mean anything);
- measured tokens per run are within a factor of two of the paper's 23.9M, or the difference is explained;
- projected cost is within an agreed budget.

The paper's authors developed their rules on some TB2.1 tasks. We should not tune our prompts on the tasks
we report.

## Known deviations before starting

To be copied into `deviations.md` when implementation begins: our own SimSwarm implementation and prompts;
our judge prompts; reference cost fitted from a rounded figure; unknown Codex CLI version; a possibly updated
GPT-6-Luna.

## Decisions needed

1. Approve tier 1 as the target.
2. Set an API budget (paper's counts imply about $80 for tier 1, before pilot and judges).
3. Provide a Linux x86-64 host.
4. Adapt Agensh's services or write our own.
5. Whether to contact the authors for prompts and code.
