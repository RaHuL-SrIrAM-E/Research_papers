# Research analysis

Source: [arXiv:2612.31265v1](https://arxiv.org/abs/2612.31265v1) (62 pages, read in full). "p." is the PDF page,
which matches the printed number. Unmarked statements report the paper. **Ours** marks our analysis.

| Document | Contents |
| --- | --- |
| [paper-notes.md](paper-notes.md) | Summary, results, limitations, extension questions |
| [architecture](architecture/architecture-analysis.md) | System, algorithms, lifecycle |
| [methodology](analysis/experimental-methodology.md) | Tasks, models, configurations, metrics |
| [feasibility](analysis/reproduction-feasibility.md) | Classification, requirements, cost |
| [plan](reproduction/reproduction-plan.md) | Roadmap, tests, validation |

## Research questions

The paper states four (§1, p.2), and adds a test on research tasks (§7):

1. **Swarm benefit** (§3): when do swarms beat a single agent, and how does this depend on task, model
   capability and channels?
2. **Behaviour** (§4): do parallel development, pipelined verification and competitive exploration occur?
3. **Communication headroom** (§5): can stronger-model guidance improve swarms?
4. **Beyond communication and coding** (§6, §7): which harness choices matter most, and do benefits carry
   over to open-ended research?

## Claims to verify

| ID | Claim | Where in paper | Reported value |
| --- | --- | --- | --- |
| C1 | A one-worker swarm can score below the single agent ("swarm debt") | §3.1–3.2, Fig. 3, Tables 2–5 | Qwen3.8-27B: 5.0–9.4 pp below at n=1 |
| C2 | Gains from more workers depend on model and task | Fig. 1, p.1 | n=8 over n=1: Qwen3.8-27B +32% to +54%; GLM-5.3-Flash +19% to +27% |
| C3 | Frontier swarms lose little when restricted to PRs | §3.3, Fig. 4 | within 3.1 pp of Full on NL2RepoBench and ProgramBench; larger, noisy effects on TB2.1 |
| C4 | Verification overlap and adopt-then-advance are rare | §4, Fig. 6 | at most 8.3% and 21% of tasks |
| C5 | Surviving code is concentrated in few workers | §4, App. G, Fig. 21 | largest contributor 44–85% |
| C6 | Stronger-model guidance helps unevenly | §5, Figs. 7, 10, 22 | Qwen3.5-9B, TB-Lite, n=4: 44.7→71.8 |
| C7 | Shared workspace often lowers debt but does not always scale better | §6.1, Fig. 11 | higher at n=1 in 8 of 12 settings |
| C8 | Completion voting cuts tokens at similar success | §6.2, Table 11 | TB2.1 23.9M→13.2M; NL2RepoBench 81.6M→52.8M |
| C9 | First-claim ownership cuts duplicate PRs, not racing claims | §6.2, Table 11 | TB2.1 duplicates 9%→1%; racing 33%→37% |
| C10 | Standup planning with standby removes most races and saves tokens on TB2.1 | §6.2, Table 11 | racing 1 of 39; 9.0M tokens/run |
| C11 | Research swarms often progress faster, but no single swarm size differs significantly from one agent | §7.1, App. K, Table 13 | p ≥ 0.05 for all 18 comparisons at 50 min |
| C12 | Under a fixed GPU budget the swarm finished behind one agent (single run each) | §7.2, App. L | KG 23.11 vs 25.84; embedding 65.95 vs 67.70 |

## Assumptions

Stated or implied by the paper:

- Replacing measured LLM latency with a fixed reference cost makes runs comparable (§2.2, App. B).
- Same model and same time horizon is a fair swarm versus single-agent comparison (§2.3). **Ours:** a swarm
  of n receives up to n times the compute, so this does not isolate the benefit of coordination.
- LLM judges measure duplicate work and message quality well enough (§6.2, App. H.3).

## Architecture

See [architecture-analysis.md](architecture/architecture-analysis.md).

## Algorithms

Algorithm 1 (p.18), adjusted time (Eqs. 1–3, p.19), standup protocol (App. J.1, p.40). Explained in the
architecture analysis.

## Datasets

ProgramBench (32 tasks), NL2RepoBench (77), Doc2RepoBench (50), Terminal-Bench 2.1 (32), TB-Lite (44),
six AutoResearchExam tasks, and two model-training tasks. See the methodology document.

## Baselines

Single agent in Codex CLI (SAS); the Agensh harness; four independent agents (GPU study only).

## Evaluation metrics

Official task reward (mean ± standard deviation over three runs), tokens per run, duplicate PRs, racing
claims, detected coordination patterns, contribution shares, judge scores.

## Underspecified details

These need an engineering decision or an answer from the authors.

| ID | Missing or unclear | Why it matters |
| --- | --- | --- |
| U1 | Worker system prompts and task kickoff, for SimSwarm, Agensh and SAS | Likely a large influence on behaviour |
| U2 | Board schema, full entry types, and how large the "bounded view" is (App. A) | Defines the Board channel |
| U3 | How a PR head is "verified" before merging (§2.1, Fig. 15, Alg. 1) | Gate on what reaches `main` |
| U4 | When updates are pushed: App. J.1 gives turn start and coordination-tool returns for DMs; the research runs push every entry (App. K.2); §3.1 mentions a pause after each turn | Changes what agents know |
| U5 | Idle and wake behaviour; Table 7 mentions a 600 s idle timeout | Affects activity and tokens |
| U6 | Tool schemas (tool names appear in Fig. 23) | Worker interface |
| U7 | Codex CLI version, Agensh version or commit, temperature, output limits | Behaviour may differ by version |
| U8 | Worktree and permission details of shared mode; container resources | Contention and isolation |
| U9 | How PR/Board/Direct were switched off in Agensh | Frontier ablations |
| U10 | Reference-cost interpolation and extrapolation; only a rounded grid is printed (Fig. 17) | Sets the time budget |
| U11 | Which 40 of 44 TB-Lite tasks §5 uses (App. H.1) | Cannot match C6 exactly |
| U12 | Prompts for the duplicate-PR, racing-claim, function and quality judges | Judged metrics |
| U13 | Exact wording of the DOV and DOV+PS rules (Table 10 summarises them) | C8–C10 |
| U14 | Adapters that run NL2RepoBench, Doc2RepoBench and TB2.1 under either harness | Most of the evaluation |
| U15 | Whether "standard deviation" is sample or population (sample is stated for Fig. 10) | Comparing spreads |
| U16 | Table 7 and Fig. 22 give different values for same-named conditions (HOW 11.4/13.1 vs 11.7/12.0; Native 11.0/9.4 vs 9.5/10.8). Table 7 may use the "matched timing cohorts" (p.35), which are not defined | Which number to target |
| U17 | What a worker does if it finishes before the horizon (not in Alg. 1) | Affects reward and tokens |

## Success criteria

Set before running experiments. These are **proposals** for the first target (Table 11 on TB2.1; see the plan)
and need approval. Matching absolute values is not required, since our harness is a reimplementation.

| Claim | Reproduced if (TB2.1, same 32 tasks, three rounds) |
| --- | --- |
| C8 | DOV uses at least 30% fewer tokens per run than baseline (paper 45%), paired sign-flip p<0.05 |
| C9 | DOV's duplicate-PR share is at most half of baseline's (paper 9%→1%) |
| C10 | DOV+PS has a racing share under 10% and uses at least 20% fewer tokens than DOV (paper 32%) |
| All three | Report success-rate differences with a confidence interval. A non-significant difference does not show equal performance |

A claim is **partially reproduced** if the direction holds but misses the threshold. If the baseline does
not show duplicate work or running to the time limit, the comparison is uninformative: report that.
