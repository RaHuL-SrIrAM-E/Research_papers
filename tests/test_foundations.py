import json
import shutil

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


def test_runs_are_kept_apart(tmp_path):
    run = start_run(tmp_path, track="extension", config={"k": 1}, seed=0, hypothesis="h01")
    assert run.path.parent == tmp_path / "results" / "extensions"
    assert json.loads((run.path / "run.json").read_text())["track"] == "extension"
    run.log_metrics({"acc": 0.5})
    with pytest.raises(FileExistsError):
        run.log_metrics({"acc": 0.9})


@pytest.mark.parametrize("track,hypothesis", [("reproduction", "h01"), ("extension", None)])
def test_track_and_hypothesis_must_agree(tmp_path, track, hypothesis):
    with pytest.raises(ValueError):
        start_run(tmp_path, track=track, config={}, seed=0, hypothesis=hypothesis)


def test_separation_check(papers):
    paper = new_paper("p", "P", papers)
    source = paper / "reproduction" / "src" / "model.py"
    source.write_text("import math\n")
    assert violations(papers) == []
    source.write_text("from extensions.h01 import better\n")
    assert len(violations(papers)) == 1


def test_mean_and_std():
    assert mean_and_std([1.0]) == (1.0, None)
    assert mean_and_std([1.0, 3.0])[0] == 2.0
