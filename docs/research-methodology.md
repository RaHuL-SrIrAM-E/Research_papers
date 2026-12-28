# Research methodology

| Stage | Done when |
| --- | --- |
| 1. Analysis | `analysis.md` lists claims, underspecified details and success criteria |
| 2. Reproduction | The method is implemented and every departure is in `deviations.md` |
| 3. Validation | Each claim has our value, run IDs and a verdict |
| 4. Investigation | Limitations and open questions are written down |
| 5. Extensions | Each hypothesis is tested against a reproduction baseline |
| 6. Report | `report.md` covers methods, results, deviations, limitations and conclusions |

## Reproduction versus extension

A change made to get closer to the paper, or forced by a constraint, is a **deviation**.
A change made to do better than the paper, or to test a new idea, is an **extension**.
If unsure, treat it as an extension.

## Experimental practice

- Fix success criteria before seeing results.
- Record config, seed, code commit and model identifiers for every run.
- Use several seeds where results vary, and report the spread.
- Hosted models change over time and may not be deterministic even with a seed. Record the exact
  model version, and keep raw responses in `artifacts/`.
- Give extensions and their baseline the same data, budget and tuning effort.
