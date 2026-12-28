# Experiment standards

## Recording a run

```python
from shared.experiment_tracking import start_run
from shared.utilities import seed_everything

seed_everything(0)
run = start_run("papers/my-paper", track="reproduction", config={"model": "..."}, seed=0)
run.log_metrics({"accuracy": accuracy})
```

For an extension, pass `track="extension"` and `hypothesis="h01_short_name"`.

`start_run` creates `results/reproduction/<run-id>/` or `results/extensions/<run-id>/` and writes
`run.json`: track, hypothesis, start time, seed, config, git commit, whether the tree had uncommitted
changes (ignoring `papers/*/results/`), Python version and platform. `log_metrics` writes
`metrics.json` once and will not overwrite it.

It raises `ValueError` if the paper directory has no `analysis.md`, if the track and hypothesis
disagree, or if the hypothesis has no `extensions/<name>/README.md`. It does not check what that
README says, and it cannot tell which code a run actually executed: choosing the right track is
your responsibility.

## Not recorded automatically

- **Models and data:** put exact model versions and dataset revisions in `config`.
- **Dependencies:** pin them in the paper's `requirements.txt`.
- **Raw outputs:** save them to `artifacts/` inside the run directory (ignored by git).

`seed_everything` seeds Python, NumPy and PyTorch. It does not force deterministic kernels, and
hosted models may vary even with a seed.

## Practice

- Commit code before runs whose numbers you will report.
- Use several seeds where results vary; report the spread (`shared.metrics.mean_and_std`) and the
  number of seeds.
- Give an extension and its baseline the same data, budget and tuning effort.
- Commit `run.json` and `metrics.json` for every reported number, and report failed runs that
  affect a conclusion.
