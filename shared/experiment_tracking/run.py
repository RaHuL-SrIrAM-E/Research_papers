import json
import platform
import subprocess
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

TRACKS = {"reproduction": "reproduction", "extension": "extensions"}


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
        # "x" refuses to overwrite results already recorded
        with (self.path / "metrics.json").open("x") as f:
            json.dump(metrics, f, indent=2)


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
    if (track == "extension") != bool(hypothesis):
        raise ValueError("extension runs need a hypothesis; reproduction runs must not have one")

    paper_dir = Path(paper_dir)
    now = datetime.now(UTC)
    run_id = f"{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    path = paper_dir / "results" / TRACKS[track] / run_id
    status = _git(paper_dir, "status", "--porcelain")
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
    text = json.dumps(record, indent=2)  # fail before creating the directory
    path.mkdir(parents=True)
    (path / "run.json").write_text(text)
    return Run(run_id, path)
