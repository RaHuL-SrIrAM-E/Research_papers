# Reproduction feasibility

Everything here is **our assessment**, as of 28 December 2026. Page references are to the paper.

## Verdict

A full reproduction is not realistic: about 29,000 runs in the main study alone, no released SimSwarm code or
prompts, and GPU serving we do not have. A **scoped reproduction of the work-delegation study (§6.2)** on
TB2.1 with GPT-6-Luna is realistic and inexpensive in API terms. It would be a reimplementation with its own
prompts, so it can test the direction and size of effects, not exact numbers.

## Classification

**D** directly reproducible · **A** reproducible with an alternative implementation · **U** depends on
unavailable resources · **I** insufficiently specified

| Component | Class | Note |
| --- | --- | --- |
| Codex CLI worker | D | Public; version used is not reported (I) |
| Gitea and Mattermost | D | Public software |
| SimSwarm harness | A | No code found. Algorithm 1 and App. A give the structure |
| Board service | A | Schema and view size unspecified (I); Agensh's MIT-licensed one could be adapted |
| Serialized fast-forward merge | A | Behaviour is clear; the "verify" step is not (I) |
| Worker prompts | I | None published for SimSwarm, Agensh runs or SAS |
| Channel ablation in SimSwarm | A | Remove tools; exact tool set per setting is inferred |
| Channel ablation in Agensh | I | We found no documented switch for it in the current repo |
| Shared and separate workspaces | A | Container details unspecified |
| Adjusted-time formula | D | Eqs. 2–3 |
| Reference cost model | A | Rounded grid printed (Fig. 17); interpolation and raw calibration not given (I) |
| DOV and DOV+PS harness behaviour | A | Table 10 and App. J.1 are detailed; DM and vote semantics are clear |
| DOV and DOV+PS prompt wording | I | Only summarised |
| LLM judges (duplicates, claims) | I | Criteria defined, prompts not given |
| Coordination-pattern detectors | A | Rules in App. G; "test-like" and "retained" need definitions |
| WHEN and HOW advisors | A | Prompts printed (pp.29–30); history bounds unspecified |
| Communication quality judge | I | Rubric anchors given, prompt not |
| Single-agent baseline | D | Codex CLI alone; kickoff prompt unspecified |
| Agensh harness on ProgramBench | D | Public repo with a reproduction guide; commit used by this paper is unknown |
| Agensh on NL2RepoBench, Doc2Repo, TB2.1 | A | Repo ships ProgramBench and DeepSWE runners only; we would write adapters |
| Qwen3.5-9B and Qwen3.8-27B results | U for us | Weights are public, but the study used 8 H200s per model |
| Research tasks, CPU | A | Needs AutoResearchExam access (not verified) and a large token budget |
| GPU model training | U | H200-hours, plus Honda and Disney evaluation data with no source given |
| Exact reward numbers | U | Hosted models change; original prompts unavailable |

## Datasets

| Dataset | Availability |
| --- | --- |
| Terminal-Bench 2.1 | Public: [harbor-framework/terminal-bench-2-1](https://github.com/harbor-framework/terminal-bench-2-1) |
| ProgramBench | Public; the Agensh guide pins a commit of `facebookresearch/ProgramBench` |
| NL2RepoBench | Public: [multimodal-art-projection/NL2RepoBench](https://github.com/multimodal-art-projection/NL2RepoBench); the offline environments must be rebuilt |
| Doc2RepoBench | BeyondSWE is on [Hugging Face](https://huggingface.co/datasets/AweAI-Team/BeyondSWE) |
| TB-Lite | Cited as an OpenThoughts blog post; we did not confirm a download |
| AutoResearchExam | Not checked beyond the paper's citation |

Dataset licenses have not been checked. Do this before downloading any.

## Requirements (none installed or added yet)

- **Python:** an API client, a Docker client or CLI wrapper, Harbor for TB2.1, `pytest`. The sign-flip and
  Fisher tests can be written with the standard library or taken from SciPy.
- **Other software:** Docker, Gitea, Mattermost with its database, Codex CLI.
- **APIs:** GPT-6-Luna (workers) and GPT-6.1-Sol (judges). GLM-5.3-Flash only if we extend to it.
- **Host:** an x86-64 Linux machine. The local machine is an arm64 Mac with 8 GB RAM and 48 GB free disk,
  which we judge too small for four workers plus the services and task images. The Agensh guide also assumes
  Linux with `sudo` and systemd. A starting guess is 16 vCPU, 64 GB RAM, 500 GB disk; measure in the pilot.

## Cost estimates

### Delegation study (Table 11): the only part with published token counts

GPT-6-Luna list price on 28 December 2026, per million tokens: input $0.10, cached input $0.01, output $0.50
([OpenAI pricing](https://developers.openai.com/api/docs/pricing)). Assumed from App. J.3: 99% input, 96.5% of
it cached, 1% output (an upper bound).

| Configuration | TB2.1, 96 runs | NL2RepoBench, 231 runs |
| --- | --- | --- |
| SimSwarm baseline | $41 | $340 |
| DOV | $23 | $220 |
| DOV+PS | $16 | $221 |
| **Total** | **$80** | **$780** |

About $860 for both, on the paper's token counts. **Excluded:** judge calls, pilot runs, failed runs, the
single-agent baseline and compute hosting. Our prompts could change token use considerably, and cache hit
rate drives the bill: with no caching the input cost would be roughly seven times higher.

### Everything else

- **Main study:** by our count 6,768 runs per frontier model, 8,208 for Qwen3.5-9B and 7,632 for Qwen3.8-27B,
  about 29,400 in total (tasks × 16 configurations including SAS × 3 repeats). Token use per configuration
  is not reported, so we give no dollar figure.
- **Research tasks:** a 12-agent run uses about 385M input tokens (§7.1). At GPT-6.2-Sol list prices ($2.00,
  cached $0.10) that is roughly $40 to $770 **per run** for input alone, depending on cache rate, which the
  paper does not give for these runs.

## Engineering decisions needed

1. Write SimSwarm ourselves, or adapt Agensh's services (MIT, attribution required) and simplify them.
2. Keep Gitea and Mattermost (faithful) or replace them with something lighter (a recorded deviation).
3. Write worker prompts. Freeze and version them before evaluation runs.
4. Choose the Board schema and view size.
5. Define "verify" before merge.
6. Fit the reference cost from Figure 17's grid, or recalibrate against the live API.
7. Write judge prompts and check them against hand labels.

Consider asking the authors for prompts, code and the TB-Lite subset; the corresponding addresses are on p.1.
