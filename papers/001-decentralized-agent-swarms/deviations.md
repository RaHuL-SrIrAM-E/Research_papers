# Deviations from the paper

| ID | Paper says | We do | Reason | Expected effect |
| --- | --- | --- | --- | --- |
| D1 | Workers are Codex CLI agents (version not given) | Our own tool loop with `shell`, `read_file`, `write_file` and coordination tools | No code released; keeps the provider replaceable | Unknown. May change success and token use considerably |
| D2 | SimSwarm harness | Reimplemented from §6.2, Algorithm 1 and Table 10 | No official code | Unknown |
| D3 | Mattermost Board and messages, Gitea pull requests | In-process Board, messages and PR records over local Git | Lighter and testable offline | Delivery timing and payloads differ |
| D4 | Board claims | A claim must list its deliverables | Needed to record first claimer and the racing proxy | May make claims more explicit than in the paper |
| D5 | Prompts and tool schemas (not published) | Ours, versioned in `prompts.py` | Not available | Could dominate differences between conditions |
| D6 | Board updates shown to a worker (size not given) | Latest 30 | Our choice (`board_view_limit`) | Older claims can drop out of view |
| D7 | Updates arrive at turn start and coordination-tool returns | A turn ends when the worker replies without a tool call. Shell commands beginning `git ` count as coordination tools | Our reading of §3.1 and Table 10 | Update timing may differ |
| D8 | Idle wake-up | 600 s (Table 7), then a fixed "continue" message | Not stated for SimSwarm | Affects how often idle workers spend tokens |
| D9 | Verification before merge | None unless `verify_command` is set; benchmark tests are never used | Procedure not specified for this study | Broken work can reach main |
| D10 | Container setup | Git is installed into the task container if missing. Repository outside the task directory; nested repositories and files over 20 MB are not versioned; nothing outside the working directory is versioned | Task images are not ours | Tasks that edit system paths are shared without merge control |
| D11 | LLM judge counts duplicate PRs and racing claims | Deterministic proxies by default (identical added lines; shared deliverable path). `judge` command with our prompts | Judging costs money; prompts not published | Proxies are not comparable with Table 11 |
| D12 | Reference cost from a Qwen3.8-27B calibration | Bilinear interpolation of the rounded grid in Fig. 17, linear extrapolation. Tool overlap is always 0 because tools start after the reply | Raw table not published | Small error in adjusted time |
| D13 | Task time limit | 15 min adjusted horizon, 1 h wall limit; Harbor agent timeout multiplied by 4 | Harbor's per-task timeout would cut runs short | Overshoot bounded differently |
| D14 | Context handling (Codex CLI) | No compaction; a worker stops at 800k input tokens | Not implemented | Long runs cost more and may lose a worker |
| D15 | No spending limit | Per-run and total budget caps | Safety | Capped runs are excluded and retried |
| D16 | Success and tokens over three rounds | Seed only shuffles condition order; none is sent to the model | API documents no seed for this model | Runs are not exactly repeatable |
| D17 | GPT-6-Luna at the time of the study | Current model under the same name | Cannot pin | Possible drift |
| D18 | Single agent | `single_agent` condition with our loop; the paper's single-agent reference is Codex CLI (§2.3) and is not in Table 11 | Requested baseline | Not a paper result; do not compare it with Table 11 |
| D19 | DOV+PS (standups, private stages) | Not implemented | Outside the requested scope | Table 11 only partly covered |
