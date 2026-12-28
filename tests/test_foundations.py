import json
import shutil
import subprocess

import pytest

from scripts.check_separation import violations
from scripts.new_paper import PAPERS, new_paper
from shared.experiment_tracking import start_run
from shared.metrics import mean_and_std


@pytest.fixture
def papers(tmp_path):
    shutil.copytree(PAPERS / "_template", tmp_path / "_template")
    return tmp_path


def test_new_paper(papers):
    paper = new_paper("some-paper", "Some Paper", papers)
    assert (paper / "README.md").read_text().startswith("# Some Paper")
    with pytest.raises(FileExistsError):
        new_paper("some-paper", "Again", papers)
    with pytest.raises(ValueError):
        new_paper("../escape", "Bad", papers)


def declare(paper, name="h01_idea"):
    (paper / "extensions" / name).mkdir()
    (paper / "extensions" / name / "README.md").write_text("Hypothesis: ...")


def test_new_paper_is_complete(papers):
    paper = new_paper("p", "P", papers)
    for name in ["README.md", "analysis.md", "deviations.md", "report.md", "requirements.txt",
                 "extensions/README.md", "reproduction/src", "reproduction/configs",
                 "results/reproduction", "results/extensions"]:
        assert (paper / name).exists(), name


def test_runs_are_kept_apart(papers):
    paper = new_paper("p", "P", papers)
    declare(paper)
    base = start_run(paper, track="reproduction", config={}, seed=0)
    run = start_run(paper, track="extension", config={"k": 1}, seed=0, hypothesis="h01_idea")
    assert base.path.parent == paper / "results" / "reproduction"
    assert run.path.parent == paper / "results" / "extensions"
    assert json.loads((run.path / "run.json").read_text())["track"] == "extension"


def test_metrics_are_written_once_and_whole(papers):
    run = start_run(new_paper("p", "P", papers), track="reproduction", config={}, seed=0)
    for bad in [object(), float("nan")]:
        with pytest.raises((TypeError, ValueError)):
            run.log_metrics({"acc": bad})
    run.log_metrics({"acc": 0.5})
    with pytest.raises(FileExistsError):
        run.log_metrics({"acc": 0.9})


@pytest.mark.parametrize(
    "track,hypothesis",
    [
        ("reproduction", "h01_idea"),
        ("reproduction", ""),
        ("extension", None),
        ("extension", ""),
        ("extension", "  "),
        ("extension", "h02_undeclared"),
        ("extension", "../extensions/h01_idea"),
        ("other", None),
    ],
)
def test_invalid_runs_are_rejected(papers, track, hypothesis):
    paper = new_paper("p", "P", papers)
    declare(paper)
    with pytest.raises(ValueError):
        start_run(paper, track=track, config={}, seed=0, hypothesis=hypothesis)
    assert [f.name for f in (paper / "results").rglob("*") if f.is_file()] == [".gitkeep"] * 2


def test_mistyped_paper_dir_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        start_run(tmp_path / "nope", track="reproduction", config={}, seed=0)
    assert not (tmp_path / "nope").exists()


def test_dirty_flag_ignores_results_only(tmp_path):
    def git(*args):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        flags = ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
        subprocess.run(["git", *identity, *flags, *args], cwd=tmp_path, check=True)

    def dirty():
        run = start_run(paper, track="reproduction", config={}, seed=0)
        return json.loads((run.path / "run.json").read_text())["git_dirty"]

    (tmp_path / "papers").mkdir()
    shutil.copytree(PAPERS / "_template", tmp_path / "papers" / "_template")
    paper = new_paper("p", "P", tmp_path / "papers")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "init")
    assert dirty() is False
    assert dirty() is False
    (paper / "reproduction" / "src" / "model.py").write_text("x = 1")
    assert dirty() is True


@pytest.mark.parametrize(
    "code,flagged",
    [
        ("import math", False),
        ("from markdown.extensions import tables", False),
        ("import extensions.h01_idea", True),
        ("from extensions.h01_idea import better", True),
        ("from extensions import h01_idea", True),
        ("from ...extensions.h01_idea import better", True),
        ("from ... import extensions", True),
    ],
)
def test_separation_check(papers, code, flagged):
    paper = new_paper("p", "P", papers)
    (paper / "reproduction" / "src" / "model.py").write_text(code + "\n")
    assert bool(violations(papers)) is flagged


def test_mean_and_std():
    assert mean_and_std([1.0]) == (1.0, None)
    assert mean_and_std([1.0, 3.0])[0] == 2.0
