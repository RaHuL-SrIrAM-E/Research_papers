# Paper notes

Source: [arXiv:2612.31265v1](https://arxiv.org/abs/2612.31265v1), preprint, "work in progress". "p." is the PDF
page.

## Executive summary

*Paper.* Swarms of coding agents could help through parallel work, mutual checking and competing solutions,
but existing systems bundle their own communication, workspace and integration designs, so it is unclear
what makes them work (§1). The authors vary these separately across up to eight agents, four models, five
benchmarks and two harnesses. They report that:

1. Gains depend on how much of the task one worker leaves undone, and must first repay a coordination cost.
2. More parallel activity does not mean more progress: verification overlap and adoption of a peer's
   solution are rare, and surviving code is concentrated in few workers.
3. Stronger-model communication advice helps the weakest model a lot, but not others reliably.
4. How the swarm is organised (harness, workspace, ownership, stopping) often matters more than which
   channels it has.

*Ours.* This is an empirical study more than a new method. Its most actionable and best-specified result is
in §6.2: simple ownership and voting rules cut tokens by a third to a half. Its broad claims rest on three
runs per configuration, without significance tests in the main tables.

## Problem, importance and gap (§1, §8)

Decentralized swarms are a way to spend more inference compute on long coding tasks without a central
controller, which would concentrate load and failure risk. Coordination is not free, and prior work reports
that multi-agent gains shrink or turn negative for strong single agents. Existing swarm systems each pair a
protocol with their own workspace and integration scheme, so their components cannot be compared.

## Measured findings and interpretations

| Measured (paper) | Authors' interpretation | Our comment |
| --- | --- | --- |
| Qwen3.8-27B: 5.0–9.4 pp below SAS at n=1; +9.4, +7.1, +1.2 pp at n=8 (TB2.1, Doc2Repo, NL2Repo) | It communicates well enough and has headroom | Eight workers get far more compute than SAS |
| Frontier, ProgramBench: Agensh about +10 pp over SAS at n=8 | Benefit needs work left over | SAS often stops before its budget (App. E), which favours the swarm |
| Frontier, NL2RepoBench: Agensh never exceeds SAS | Limited divisible work | SimSwarm does exceed SAS there for GLM (55.6 vs 49.7), so it is also harness-dependent |
| Qwen3.5-9B stays below SAS on average; Doc2Repo SAS scores 3.2 because 117 of 150 runs submit only the scaffold | Weak models struggle to coordinate | The Doc2Repo gain is mostly delivery, as the authors note (§3.2) |
| PR-only within 3.1 pp of Full on NL2Repo and ProgramBench; TB2.1 differences up to 10.4 pp, SD up to 12.5 | Channel richness matters little | Few runs cannot show small effects are absent |
| Overlapping verification ≤8.3%, adopt-and-advance ≤21% | Expected swarm edges are rare | The detectors are strict by design (App. G) |
| TB-Lite, 9B: 44.7→71.8 with WHEN+HOW | Communication headroom is large for weak models | The advisor can add problem-solving help, not only better communication (§5, App. H.5) |
| HOW scores higher on 37 of 40 judged quality comparisons but reward often does not improve | Better messages do not guarantee better outcomes | The same model writes and judges the messages (acknowledged) |
| Shared vs separate, GPT-6-Luna ProgramBench n=8: 37.9 vs 19.1 | Integration is the bottleneck | See below on "up to 2×" |
| DOV: tokens 23.9M→13.2M (TB2.1), 81.6M→52.8M (NL2Repo); success differences p≥0.09 | Undecided stopping wastes tokens | Non-significance is not equivalence: TB2.1 means fall 68.8→66.7→64.6 |
| Research tasks: no swarm size differs significantly from one agent at 50 minutes | Swarms speed progress but hit merge and grading limits | §7.1's "generally outperform" is stronger than App. K supports |
| GPU training: swarm behind single agent | Early stopping and objective mismatch | One run each |

### Where swarms or the proposed changes do not win

- NL2RepoBench with Agensh (frontier), TB-Lite with Qwen3.5-9B, and most n=1 cases.
- SimSwarm with separate workspaces loses score as agents are added on ProgramBench, and trails Agensh by
  23.7 pp (GPT-6-Luna) and 15.0 pp (GLM) at n=8 (§6.1).
- Agensh scores at most 1.1% with Qwen3.5-9B on NL2RepoBench and Doc2RepoBench (Table 4).
- At n=8, Agensh still beats the best SimSwarm setting on ProgramBench by 4.9 and 3.9 pp (App. I).
- All assisted variants underperform for Qwen3.8-27B on NL2RepoBench, and for GPT-6-Luna on TB2.1 at n=8.

## Limitations acknowledged by the authors

The paper has no single limitations section. Stated in passing:

- Adjusted time does not remove serving effects on ordering and failures, or non-inference bottlenecks (App. B).
- TB2.1 channel results are noisy (§3.3).
- Assistance does not separate better communication from stronger problem solving (§5, App. H.5); function
  labels do not verify content; the quality judge may favour its own style (App. H.3).
- Delegation scores are not comparable with the main evaluation (§6.2).
- Research-task results hold for one model, one protocol, one-hour budget and shared CPU (§7.1); GPU results
  are single runs; some line attribution is partial (Fig. 21).

## Additional limitations (ours)

1. **Compute is not matched.** A swarm gets up to n times the tokens of SAS. There is no independent-agents
   or best-of-n baseline at equal budget for the coding benchmarks (Fig. 18b gives best-of-three for both).
2. **"Sharing a workspace can improve scores by up to 2×"** is SimSwarm shared against SimSwarm separate
   (37.9 vs 19.1). Agensh with *separate* workspaces scores 42.8 in the same cell (Table 2), so sharing is not
   the only fix.
3. **The delegation rules were developed on part of TB2.1** (App. J.5). The ablations use other tasks, but the
   headline 32-task TB2.1 results (Fig. 12) include the development tasks.
4. **Harness comparisons change several things at once** (routing, Board lifecycle, merge policy).
5. **Small n with many comparisons** and no correction in the main study.
6. **Table 7 and Figure 22 disagree** for same-named conditions (U16 in `analysis.md`).
7. **No code, prompts or trajectories were found**, so the analysis cannot be checked from the paper alone.

## Sensitivity

| Finding | Likely sensitive to |
| --- | --- |
| Size of swarm gains | Model, task selection (hardest ProgramBench, TB by timeout), horizon |
| Swarm debt | Harness prompts and update pauses; SAS early exit |
| Channel ablation | Harness (Agensh vs SimSwarm differ), benchmark, run noise |
| Behaviour rates | Detector thresholds (30 s, 300 s) |
| Token savings | Horizon length (savings are mostly after the first merge, App. J.4), model, prompt wording |

## Candidate research questions for extensions

Not implemented. Each needs a reproduced baseline first, and its own `extensions/hNN_*/README.md`.

### RQ1. Does swarm benefit survive an equal compute budget?

- **Grounding:** no matched-budget baseline for coding tasks; the GPU study's independent agents were also
  inconsistent (§7.2).
- **Test:** n-agent swarm vs n independent agents with test-free selection vs one agent with n× budget.
- **Refuted if** the swarm matches or beats both at equal tokens with a confidence interval excluding zero.

### RQ2. Does enforced, transferable ownership beat first-claim ownership?

- **Grounding:** O cut duplicate PRs but not claim races, and the harness does not refuse writes (Table 10);
  standup planning removed races at the price of an up-front phase.
- **Test:** atomic claims with leases and hand-off, enforced on write, against DOV and DOV+PS.
- **Measure:** racing claims, duplicate PRs, tokens, success.

### RQ3. Can a swarm decide its own size and when to stop, safely?

- **Grounding:** 18–21% of vote-ended TB2.1 runs stop on a failing commit (App. J.4); the planner used
  standby in 92 of 96 TB2.1 plans but 1 of 231 NL2RepoBench plans.
- **Test:** wake and retire workers on observed signals; require an independent check before a vote counts.
- **Measure:** failing stops and tokens saved, on tasks not used to design the rule.

### RQ4. Which updates are worth delivering, and when?

- **Grounding:** channel removal changes little (§3.3); at n=12 an agent receives about 1,100 updates an hour
  and a result is opened by at most 7% of peers (App. K); free communication inference helps (Table 8).
- **Test:** fixed channels, vary delivery (push all, pull, relevance-filtered).
- **Measure:** reward, tokens, uptake.

### RQ5. What limits scaling: divisible work or integration?

- **Grounding:** merge refusals rise from 9% to 35% between 4 and 12 agents (§7.1); shared and separate
  workspaces diverge by benchmark (Fig. 11).
- **Test:** vary merge policy and workspace separately, up to n=16, on tasks with measured divisibility.
- **Measure:** refusal rate, time in integration, retained work per agent.
