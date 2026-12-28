# Contributing

## Adding a paper

Run `python scripts/new_paper.py <slug> --title "..."`, then complete `analysis.md` before writing code.
A paper with conflicting dependencies gets its own virtual environment; list them in its `requirements.txt`.

## Rules

1. `reproduction/` follows the paper. Every departure goes in `deviations.md`, including forced ones
   (unavailable model, smaller dataset, missing hyperparameter).
2. Improvements go in `extensions/h01_short_name/`, each with its hypothesis in a `README.md`. Extensions may import from the
   reproduction; the reproduction never imports from an extension.
3. Every reported number traces to a run directory under `results/`.
4. Report negative and failed results.
5. Beyond the initial helpers, code moves into `shared/` once a second paper needs it. Changing `shared/` can change earlier
   results, so note it in the pull request.
6. Never commit datasets, model weights, API keys or `.env` files.

Contributions are accepted under the Apache License 2.0.

## Before a pull request

```bash
ruff check . && pytest && python scripts/check_separation.py
```

CI runs the same three checks.
