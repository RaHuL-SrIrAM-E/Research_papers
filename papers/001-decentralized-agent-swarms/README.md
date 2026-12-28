# Decentralized Agent Swarms: How Do Agents Communicate and Coordinate?

- **Paper:** [arXiv:2612.31265v1](https://arxiv.org/abs/2612.31265v1), H. Shi, S. Bansal, Z. Liu, S. Pandit,
  Y. Zhao, Y. Li, J. Wang, S. Joty, S. Yavuz (Salesforce AI Research), preprint, 18 December 2026
- **Official code:** none found for SimSwarm or the experiments (searched 28 December 2026). The Agensh
  harness the paper builds on is public: [microsoft/Agensh](https://github.com/microsoft/Agensh) (MIT)
- **Stage:** reproduction (implementation written and mock-tested; no experiment run)
- **Reproduction outcome:** not yet evaluated (reproduced / partially reproduced / not reproduced)

## What is implemented

The work-delegation study (§6.2) on Terminal-Bench 2.1. It is our own implementation from the paper, not the
authors' code. Read `deviations.md` before comparing any number. **No model has been called and no result
exists.**

| Condition | Paper name | Workers | Rules |
| --- | --- | --- | --- |
| `single_agent` | none (our addition) | 1 | no Git layer, no communication |
| `swarm_unrestricted` | SimSwarm | 4 | none |
| `swarm_ownership` | DO (App. J.5) | 4 | ownership, faster DM delivery |
| `swarm_ownership_voting` | DOV | 4 | ownership, faster DM delivery, completion voting |

Ownership is an instruction to the workers, as in Table 10: the harness records the first claimer, lets other
writes through, and logs them as `ownership_violations`. DOV+PS is not implemented.

Code in `reproduction/src/swarm_delegation/`:

| Module | Contents |
| --- | --- |
| `config`, `configs/` | Settings; one file per condition |
| `llm`, `openai_responses` | Provider-independent client, retries, scripted client, one stdlib HTTP adapter |
| `agent`, `swarm`, `prompts`, `tools` | Worker loop, stopping rules, run of one task |
| `coordination` | Board, direct messages, claims, votes |
| `gitrepo`, `verification` | Private worktrees, pull requests, serialized fast-forward merges |
| `accounting`, `events` | Tokens, cost, adjusted time, JSONL log |
| `benchmark`, `harbor_agent` | Mock tasks; Terminal-Bench 2.1 through Harbor |
| `experiment`, `metrics`, `judge`, `report`, `cli` | Run matrix, resume, records, statistics |

## Setup and offline checks

From the repository root. No key or network is needed after installation.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
export PYTHONPATH="$PWD/papers/001-decentralized-agent-swarms/reproduction/src"

pytest
python -m swarm_delegation check   # print the plan; makes no calls
python -m swarm_delegation mock    # every condition on a toy task, scripted agents
```

`mock` writes its records to a temporary directory and refuses to write inside the repository. Its output
says nothing about the paper.

## Configure a model provider

Settings are in `reproduction/configs/experiment.toml`. Keys never go in a file.

1. `export OPENAI_API_KEY=...` in your shell (the variable name is `model.api_key_env`).
2. Check `[model]` (default: `gpt-6-luna`, medium effort, as in the paper) and `[pricing]`. The prices were
   read on 28 December 2026; cost tracking and the budget caps are only as good as these numbers.
3. Check `[budget]`: default $2 per run and $100 per experiment name. Calls already in flight can overshoot
   a cap slightly.

For another OpenAI-compatible Responses endpoint, set `base_url` and `model`. For any other API, set
`provider = "my_module:MyClient"`. `MyClient(model_config)` must offer
`async def complete(request: LLMRequest) -> LLMResponse` (see `llm.py`), raise the `LLMError` subclasses
there, and be importable through `PYTHONPATH`. Retries are added for you.

The bundled OpenAI adapter follows the public API documentation and is tested only against hand-written
responses. Treat your first real run as its test.

## Run the experiments

These commands spend money. Docker must be running. Terminal-Bench task images are `amd64`, so use an x86-64
Linux host; on an Apple Silicon Mac they run emulated, which distorts timing. Harbor needs Python 3.12 or
newer; we tested 3.13.

```bash
pip install -r papers/001-decentralized-agent-swarms/requirements.txt
git clone https://github.com/harbor-framework/terminal-bench-2-1 ../terminal-bench-2-1
git -C ../terminal-bench-2-1 checkout 12b7565679ce5006230b820666353673a133db93
TB="$PWD/../terminal-bench-2-1/tasks"

# 0. Free: check that Harbor and a task's grader work on this machine
harbor run -p "$TB/bn-fit-modify" -a oracle

# 1. Free: validate the configuration and the 32 tasks
python -m swarm_delegation check --tasks-dir "$TB"

# 2. Paid smoke test: one task, one condition, kept apart from real results by its name
python -m swarm_delegation run --allow-paid-calls --tasks-dir "$TB" \
    --name smoke-1 --task bn-fit-modify --condition swarm_unrestricted --rounds 1
python -m swarm_delegation report --name smoke-1

# 3. Paid full study: 4 conditions x 32 tasks x 3 rounds = 384 runs, one at a time
python -m swarm_delegation run --allow-paid-calls --tasks-dir "$TB"

# 4. Paid: judge duplicate PRs and racing claims as in App. J.3
python -m swarm_delegation judge --allow-paid-calls --max-cost 20

python -m swarm_delegation report
```

- Rerun command 3 to resume. Completed runs are skipped; failed ones are retried in a new record.
- A run stopped by the per-run budget counts as failed and is retried every time. Raise the cap under a new
  `--name` rather than letting it loop.
- Changing model, swarm settings, conditions or prompts requires a new experiment name; the runner refuses
  otherwise.
- Cost: the paper's token counts imply about $41 for the baseline and $23 for DOV on these tasks
  (`analysis/reproduction-feasibility.md`). It gives no counts for DO, and the single agent is ours. Our
  prompts and harness may use quite different amounts, so size the budget from the smoke test.
- The paper's authors developed their rules on some TB2.1 tasks. For pilots that may change prompts, pass
  `--task-list` with tasks outside `configs/tasks_tb21.txt`.

Each run is recorded in `results/reproduction/<run-id>/`: `run.json`, `result.json`, `metrics.json`, and
`artifacts/` (event log with model outputs, Harbor logs; not committed).

## Contents

- `analysis.md`: research analysis index (claims, success criteria, ambiguities)
- `paper-notes.md`: summary, results, limitations, extension questions
- `architecture/architecture-analysis.md`: system, algorithms, lifecycle
- `analysis/experimental-methodology.md`: tasks, models, configurations, metrics
- `analysis/reproduction-feasibility.md`: what can be reproduced, requirements, cost
- `reproduction/reproduction-plan.md`: implementation roadmap
- `reproduction/`: implementation of the §6.2 delegation study (`src/`, `configs/`)
- `tests/`: offline tests with scripted agents
- `deviations.md`: every departure from the paper
- `extensions/`: our modifications, one directory per hypothesis (none yet)
- `results/`: run records, split by track
- `report.md`: findings
