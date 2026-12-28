import json
import platform
import re
import subprocess
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

TRACKS = {"reproduction": "reproduction", "extension": "extensions"}
HYPOTHESIS_ID = re.compile(r"h\d{2}_[a-z0-9_]+")
EXCLUDE_RESULTS = ":(top,exclude,glob)papers/*/results/**"


def _git(cwd: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return done.stdout.strip()


@dataclass(frozen=True)
class Run:
    id: str
    path: Path

    def log_metrics(self, metrics: dict[str, float]) -> None:
        text = json.dumps(metrics, indent=2, allow_nan=False)  # fail before creating the file
        # "x" refuses to overwrite results already recorded
        with (self.path / "metrics.json").open("x") as f:
            f.write(text)


def start_run(
    paper_dir: Path | str,
    *,
    track: str,
    config: dict,
    seed: int,
    hypothesis: str | None = None,
) -> Run:
    if track not in TRACKS:
        raise ValueError(f"track must be one of {sorted(TRACKS)}, got {track!r}")
    if (track == "extension") != (hypothesis is not None):
        raise ValueError("extension runs need a hypothesis; reproduction runs must not have one")

    paper_dir = Path(paper_dir)
    if not (paper_dir / "analysis.md").is_file():
        raise ValueError(f"not a paper directory (no analysis.md): {paper_dir}")
    if hypothesis is not None:
        declared = paper_dir / "extensions" / hypothesis / "README.md"
        if not HYPOTHESIS_ID.fullmatch(hypothesis) or not declared.is_file():
            raise ValueError(
                f"hypothesis {hypothesis!r} must name a directory like h01_short_name "
                "under extensions/ that contains a README.md"
            )
    now = datetime.now(UTC)
    run_id = f"{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    path = paper_dir / "results" / TRACKS[track] / run_id
    # run records from earlier runs do not make the code dirty
    status = _git(paper_dir, "status", "--porcelain", "--", ":/", EXCLUDE_RESULTS)
    record = {
        "id": run_id,
        "track": track,
        "hypothesis": hypothesis,
        "started_at": now.isoformat(),
        "seed": seed,
        "config": config,
        "git_commit": _git(paper_dir, "rev-parse", "HEAD"),
        "git_dirty": None if status is None else bool(status),
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    text = json.dumps(record, indent=2, allow_nan=False)  # fail before creating the directory
    path.mkdir(parents=True)
    (path / "run.json").write_text(text)
    return Run(run_id, path)
