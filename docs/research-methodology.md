# Research methodology

Each paper lives in `papers/<slug>/`, created with `scripts/new_paper.py`.

| Stage | Where | Done when |
| --- | --- | --- |
| 1. Analysis | `analysis.md` | Claims, underspecified details and success criteria are listed |
| 2. Reproduction | `reproduction/`, `deviations.md` | The method is implemented and every departure is recorded |
| 3. Validation | `results/reproduction/`, `report.md` | Each claim has our value, run IDs and a verdict |
| 4. Investigation | `report.md`, "Open questions" | Limitations and unanswered questions are written down |
| 5. Extensions | `extensions/`, `results/extensions/` | Each hypothesis is tested against a reproduction baseline |
| 6. Reporting | `report.md` | Methods, results, deviations, limitations and conclusions are covered |

Update the stage in the paper's `README.md` and the table in `papers/README.md` by hand.

## Reproduction versus extension

A change made to get closer to the paper, or forced by a constraint, is a **deviation**.
A change made to do better than the paper, or to test a new idea, is an **extension**.
If unsure, treat it as an extension.

See [reproduction guidelines](reproduction-guidelines.md) for stages 1 to 3 and
[experiment standards](experiment-standards.md) for running and reporting experiments.
