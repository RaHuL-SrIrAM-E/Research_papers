# Reproduction guidelines

## Before writing code

Complete `analysis.md`. Give each claim an ID, and decide how close counts as reproduced before
seeing any result.

## Sources

Use the paper first, then its appendix, official code and author statements. Where they disagree or
say nothing, record the choice made in `deviations.md`. Note the license of any official code before
copying from it.

## Deviations

Record every departure in `deviations.md`, including forced ones: a different or unavailable model,
a smaller dataset, fewer seeds, a guessed hyperparameter. State the expected effect on results.

## Separation

`reproduction/` never imports from `extensions/`. `python scripts/check_separation.py` checks import
statements only. It does not catch dynamic imports, `sys.path` changes or copied code, so reviewers
must check those.

## Outcome

Give each claim a verdict in `report.md`, then an overall outcome in the paper's `README.md`:
reproduced, partially reproduced or not reproduced. A failed reproduction is a result: report it.
