import asyncio
import os
import socket
import sys
from pathlib import Path

import pytest

PAPER = Path(__file__).resolve().parents[1]
CONFIGS = PAPER / "reproduction" / "configs"
sys.path.insert(0, str(PAPER / "reproduction" / "src"))

from swarm_delegation.config import Condition, SwarmSettings  # noqa: E402
from swarm_delegation.env import LocalEnvironment  # noqa: E402
from swarm_delegation.events import EventLog  # noqa: E402
from swarm_delegation.llm import ScriptedClient  # noqa: E402
from swarm_delegation.swarm import Swarm  # noqa: E402


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No test may reach the network or see a real API key."""

    def refuse(*args, **kwargs):
        raise AssertionError("tests must not open network connections")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    for name in [n for n in os.environ if n.endswith("API_KEY")]:
        monkeypatch.delenv(name)


def condition(**overrides):
    base = dict(name="c", n_agents=2, coordination=True)
    return Condition(**{**base, **overrides})


def settings(tmp_path, **overrides):
    base = dict(
        horizon_sec=20, wall_limit_sec=60, idle_timeout_sec=0.05, reference_cost="",
        workdir=str(tmp_path / "app"), state_dir=str(tmp_path / "state"),
    )
    return SwarmSettings(**{**base, **overrides})


class Harness:
    def __init__(self, tmp_path: Path):
        self.root = tmp_path.resolve()
        self.workdir = self.root / "app"
        self.workdir.mkdir()
        self.env = LocalEnvironment(str(self.workdir))
        self.log = EventLog()
        self.clients = {}

    def swarm(self, cond=None, scripts=None, *, config=None, **kwargs):
        cond = cond or condition()
        for i in range(cond.n_agents):
            name = f"w{i + 1}"
            self.clients[name] = ScriptedClient((scripts or {}).get(name, []))
        config = config or settings(self.root, horizon_sec=1.5)
        return Swarm(cond, config, self.env, self.clients.__getitem__, self.log, **kwargs)

    def run(self, cond=None, scripts=None, **kwargs):
        swarm = self.swarm(cond, scripts, **kwargs)
        return swarm, asyncio.run(swarm.run("do the task"))


@pytest.fixture
def harness(tmp_path):
    return Harness(tmp_path)


def call(name, **arguments):
    return {"calls": [[name, arguments]]}


def shell(command):
    return call("shell", command=command)


def commit(path, text):
    return shell(f"printf '{text}\\n' > {path} && git add -A && git commit -qm {path}")


INTEGRATE = call("integrate", title="change")
