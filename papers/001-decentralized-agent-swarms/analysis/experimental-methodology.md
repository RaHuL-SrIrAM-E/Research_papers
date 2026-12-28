# Experimental methodology

Source: [arXiv:2612.31265v1](https://arxiv.org/abs/2612.31265v1). "p." is the PDF page.

## Models (§2.1, p.3)

| Model | Class | Access | Used for |
| --- | --- | --- | --- |
| GPT-6-Luna | Frontier | Remote API | Main study, delegation study, WHEN advisor, function labels |
| GLM-5.3-Flash | Frontier | Remote API | Main study |
| Qwen3.8-27B | Open-weight | Local, H200, TP=4 DP=2 | Main study, assistance |
| Qwen3.5-9B | Open-weight | Local, H200, TP=2 DP=4 | Main study, assistance |
| GPT-6.1-Sol | Helper | API | HOW advisor, frontier assistance, judges |
| GPT-6.2-Sol | Frontier | API | Research tasks (CPU), idea labels |

Main evaluation uses high reasoning effort (App. J.2, p.40). Temperature, output limits and Codex CLI version
are not reported. Hardware for serving is from Figure 17 (p.19).

## Benchmarks (§2.3, App. C, pp.20–21)

| Benchmark | Tasks | Selection | Adjusted horizon | Models |
| --- | --- | --- | --- | --- |
| ProgramBench | 32 of 200 | Lowest best score on the official leaderboard | 2 h | Frontier |
| NL2RepoBench | 77 of 104 | Gold solution passes all tests offline | 30 min | All four |
| Doc2RepoBench (BeyondSWE) | 50 | All | 30 min | Open-weight |
| Terminal-Bench 2.1 | 32 | By official timeout, two longest excluded | 50% of official (15–30 min) | Frontier, Qwen3.8-27B |
| TB-Lite | 44 | Official timeout over 20 min | 50% of official (15 or 30 min) | Qwen3.5-9B |

Task names are listed on pp.20–21; we checked that each list has the stated count. NL2RepoBench runs
without network access.

## Baselines

- **SAS:** the same model in Codex CLI without the swarm harness.
- **Agensh:** the more complex harness.
- **n=1 swarm:** used to measure harness overhead ("swarm debt").
- **Four independent agents with development-based selection:** only in the GPU training study (§7.2).

## Configurations

Swarm sizes n ∈ {1, 4, 8} (coding).

| Study | Harness and settings | Models | Where |
| --- | --- | --- | --- |
| Primary channel ablation, frontier | Agensh: PR, PR+Board, Full | GPT-6-Luna, GLM | Tables 2–3 |
| Primary channel ablation, open-weight | SimSwarm separate: PR, PR+Board, Full | Qwen | Tables 4–5 |
| Cross-harness | The other harness, Full only | All | Tables 2–5 |
| Workspace | SimSwarm shared vs separate, Full | All | Fig. 11, Tables 2–5 |
| Communication assistance | Native, WHEN, HOW, WHEN+HOW; n ∈ {4, 8}; Full | Qwen (SimSwarm), frontier (Agensh, TB2.1) | §5, App. H |
| Work delegation | SimSwarm shared Full vs DOV vs DOV+PS; n=4; medium effort | GPT-6-Luna | §6.2, App. J |
| Rule ablations | DO, DV, planning only, standby only; 14 TB2.1 tasks | GPT-6-Luna | App. J.5 |
| Research, CPU | SimSwarm shared Full; n ∈ {1, 4, 6, 12}; 1 h wall clock; 4 shared cores | GPT-6.2-Sol | §7.1, App. K |
| Research, GPU | Single, 4 independent, 4 Agensh; 16 researcher-hours and 16 H200-hours per group | not stated in the text we read | §7.2, App. L |

The **work-delegation study differs from the main evaluation**: TB2.1 horizon is 15 minutes for every task,
reasoning effort is medium, and adjusted time uses the *Qwen3.8-27B* reference cost. Its scores are not
comparable with Table 2 (App. J.2).

## Repetitions

| Study | Runs |
| --- | --- |
| Main coding study | 3 per task and configuration |
| Delegation | 3 rounds: 96 (TB2.1) and 231 (NL2RepoBench) per configuration |
| Rule ablations | 42 per configuration |
| Research, CPU | 6 tasks × (12 at n=1 + 3 at each of n=4, 6, 12) = 126; plus 40 equal-agent-hour runs on 10 other tasks |
| Research, GPU | **1** per setup (App. L) |
| Table 8 (free communication inference) | 3 |

Seeds are not reported.

## Metrics

| Metric | Definition | Where |
| --- | --- | --- |
| Reward | Official task reward, mean ± standard deviation over three runs; pp for single benchmarks, relative change for averages | §2.3 |
| Swarm debt | n=1 swarm below SAS | §3.1 |
| Tokens per run | Input plus output, all workers; 96–97% of input is cached, output under 1% | App. J.3 |
| Duplicate PR | Later PR by another worker adding the same content (judge: GPT-6.1-Sol, medium effort) | App. J.3 |
| Racing claim | Repeats a peer's claim that had not yet reached the claimant | App. J.3 |
| Parallel development | Two agents change disjoint files, windows overlap ≥30 s, both retained | App. G |
| Pipelined verification | Successful test-like check ≥2 s overlapping a peer's retained progress | App. G |
| Competitive exploration | Different versions of a file within 300 s, overlap ≥30 s; loser builds on winner and delivers another file | App. G |
| Contribution shares | Surviving-line and retained-file attribution | App. G |
| Communication behaviour | Reciprocal pairs within 120 s, peer-mentioned claims, artifact relays within 300 s | App. F.1 |
| Communication function and quality | LLM taxonomy (Table 6); five dimensions scored 0–4 | App. H.3 |

## Statistics

Main tables report mean and standard deviation only, with no significance tests. The delegation study uses
a two-sided paired sign-flip test over tasks (50,000 draws), with Fisher's exact test for some counts (App.
J.4–J.5). The research tasks use exact permutation tests and state that they are not corrected for multiple
tasks (App. K.3).

## Infrastructure described

Local H200 serving for the open-weight models; remote APIs for the others; container per task or per worker;
Gitea, Mattermost and a Board service. Total machines, concurrency and container resources for the coding
study are not reported.
