import asyncio
import json
import shutil
from dataclasses import replace

import pytest
from conftest import CONFIGS, INTEGRATE, call, commit, condition, settings, shell
from swarm_communication import cli
from swarm_communication.metrics import compute
from swarm_communication.mock import script
from swarm_communication.report import analyse, attach_metrics, render
from swarm_communication.study import validate
from swarm_delegation import separate
from swarm_delegation.benchmark import MockBenchmark, TerminalBench
from swarm_delegation.config import ConfigError, ModelConfig, Pricing, load_experiment
from swarm_delegation.env import ExecResult
from swarm_delegation.experiment import run_experiment
from swarm_delegation.separate import DockerContainer, DockerPeers, LocalPeers
from swarm_delegation.tools import tools_for

PR_ONLY = ("pr",)
PR_BOARD = ("pr", "board")
FULL = ("pr", "board", "direct")


def study():
    return load_experiment(CONFIGS / "communication.toml")


def outputs(client):
    return [i["output"] for i in client.requests[-1].items if i["type"] == "tool_result"]


def seen(client):
    return json.dumps(client.requests[-1].items)


# the study definition --------------------------------------------------------


def test_shipped_conditions_are_the_papers_grid():
    config = study()
    validate(config)
    cells = {(c.n_agents, c.channels) for c in config.conditions}
    assert cells == {(n, ch) for n in (1, 4, 8) for ch in (PR_ONLY, PR_BOARD, FULL)}
    for c in config.conditions:
        assert c.workspace == "separate" and c.coordination
        assert not (c.ownership_rule or c.fast_dm or c.completion_voting)
    assert config.swarm.horizon_fraction == 0.5 and config.model.reasoning_effort == "high"


@pytest.mark.parametrize(
    "change",
    [
        {"completion_voting": True},
        {"ownership_rule": True},
        {"fast_dm": True},
        {"workspace": "shared"},
        {"channels": ("pr", "direct")},  # not evaluated in the paper
        {"channels": PR_BOARD},  # duplicates another cell
    ],
)
def test_unfair_studies_are_rejected(change):
    config = study()
    first = replace(config.conditions[0], **change)
    with pytest.raises(ConfigError):
        validate(replace(config, conditions=(first, *config.conditions[1:])))


@pytest.mark.parametrize(
    "bad",
    [
        {"channels": ("board",)},
        {"channels": ("pr", "smoke")},
        {"workspace": "cloud"},
        {"channels": PR_ONLY, "ownership_rule": True},
        {"channels": PR_BOARD, "fast_dm": True},
    ],
)
def test_impossible_channel_settings_are_rejected(bad):
    with pytest.raises(ConfigError):
        condition(**bad)


# channels --------------------------------------------------------------------


@pytest.mark.parametrize(
    "channels,board,direct", [(PR_ONLY, False, False), (PR_BOARD, True, False), (FULL, True, True)]
)
def test_tools_and_prompt_follow_the_channels(harness, channels, board, direct):
    harness.run(condition(channels=channels), config=settings(harness.root, horizon_sec=0.2))
    request = harness.clients["w1"].requests[0]
    names = {t.name for t in request.tools}
    assert {"pr_open", "integrate", "pr_comment"} <= names
    assert ("board_post" in names) is board and ("Board" in request.system) is board
    assert ("send_broadcast" in names) is direct
    assert ("direct messages" in request.system) is direct
    assert "Ownership rule" not in request.system and "vote" not in request.system


def test_full_channel_prompt_text_is_unchanged_from_the_delegation_study(harness):
    harness.run(condition(), config=settings(harness.root, horizon_sec=0.2))
    assert (
        "Coordinate through the Board (`board_post`, `board_read`), direct messages "
        "(`send_direct`, `send_broadcast`) and pull requests (`pr_list`, `pr_read`, "
        "`pr_comment`, `pr_open`). Before starting on something, post a claim"
    ) in harness.clients["w1"].requests[0].system
    assert [t.name for t in tools_for(condition())][-1] == "integrate"


def test_a_disabled_channel_cannot_be_used(harness):
    scripts = {"w1": [call("send_broadcast", text="psst"),
                      call("board_post", type="fact", text="psst")]}
    harness.run(condition(channels=PR_ONLY), scripts)
    assert all("unknown tool" in o for o in outputs(harness.clients["w1"]))
    assert not harness.log.of("queued") and "psst" not in seen(harness.clients["w2"])


@pytest.mark.parametrize("push", [True, False])
def test_pr_discussion_is_pushed_or_only_read(harness, push):
    scripts = {
        "w1": [commit("a.txt", "x"), call("pr_open", title="t"),
               call("pr_comment", id=1, text="please review this")],
        "w2": [{"delay": 0.5, **shell("true")}, {"delay": 0.2, **call("pr_read", id=1)}],
    }
    config = settings(harness.root, horizon_sec=1.5, push_pr_updates=push)
    harness.run(condition(channels=PR_ONLY), scripts, config=config)
    client = harness.clients["w2"]
    assert "please review this" in outputs(client)[1]  # pr_read always shows it
    pushed = [e for e in harness.log.of("delivery") if e["worker"] == "w2"]
    assert bool(pushed) is push


# instrumentation --------------------------------------------------------------


def test_delivery_is_recorded_with_latency_and_undelivered_copies(harness):
    scripts = {
        "w1": [call("send_broadcast", text="hello all")],
        "w2": [{"delay": 0.3, **call("board_read")}],
        "w3": [{"delay": 30}],  # never gets another turn
    }
    swarm = harness.swarm(condition(n_agents=3), scripts, config=settings(harness.root,
                          horizon_sec=1.0, wall_limit_sec=1.5))
    asyncio.run(swarm.run("t"))
    metrics = compute(harness.log.events)
    assert metrics["sent"]["broadcast"] == 1
    assert metrics["copies_queued"]["broadcast"] == 2
    assert metrics["copies_delivered"]["broadcast"] == 1
    assert metrics["copies_undelivered"]["broadcast"] == 1
    assert metrics["delivery_latency_sec"]["max"] >= 0.25
    assert metrics["workers"]["w2"]["received"] == 1
    assert metrics["estimated_tokens_written"] == len("hello all") // 4


def event(kind, time=0.0, **data):
    return {"kind": kind, "time": time, **data}


def events(*extra):
    return [event("system_prompt", worker=w) for w in ("w1", "w2")] + list(extra)


def dm(sender, recipient, time, text="x"):
    return event("message", time, sender=sender, recipient=recipient, text=text)


def board(author, time, text, deliverables=()):
    return event("board", time, author=author, type="fact", text=text,
                 deliverables=list(deliverables))


@pytest.mark.parametrize("gap,expected", [(120, True), (121, False)])
def test_reciprocal_pair_window(gap, expected):
    log = events(dm("w1", "w2", 0), dm("w2", "w1", gap))
    assert compute(log)["has_reciprocal_pair"] is expected


@pytest.mark.parametrize("gap,expected", [(300, 1), (301, 0)])
def test_artifact_relay_window(gap, expected):
    log = events(board("w1", 0, "editing src/model.py, e.g. the loader"),
                 board("w1", 1, "src/model.py again"), board("w2", gap, "saw src/model.py"))
    assert compute(log)["artifact_relays"] == expected


def test_duplicates_claims_comments_and_contributions():
    claim = event("claim", worker="w2", text="w1 has the parser, I take tests", id=1)
    log = events(
        dm("w1", "w2", 0, "Same  text"), dm("w1", "w2", 1, "same text"),
        dm("w2", "w1", 2, "same text"), claim,
        event("pr", id=1, author="w1", title="a", files=["a", "b"]),
        event("pr", id=2, author="w2", title="b", files=["b"]),
        event("merge", worker="w1", pr=1), event("merge", worker="w2", pr=2),
        event("pr_comment", worker="w2", pr=1, text="looks fine"),
    )
    metrics = compute(log)
    assert metrics["duplicate_messages"] == 1
    assert metrics["texts_written_by_several_workers"] == 1
    assert metrics["peer_mentioned_claims"] == 1
    assert metrics["has_cross_author_pr_comment"] is True
    assert metrics["workers"]["w1"]["final_files"] == 1
    assert metrics["workers"]["w2"]["final_files"] == 1


def test_an_empty_run_has_metrics():
    metrics = compute([])
    assert metrics["delivery_latency_sec"]["mean"] is None and metrics["workers"] == {}


# separate workspaces ----------------------------------------------------------


def separate_run(harness, scripts, **kwargs):
    peers = LocalPeers()
    cond = condition(workspace="separate")
    config = settings(harness.root, horizon_sec=2.5)
    swarm, result = harness.run(cond, scripts, config=config, peers=peers, **kwargs)
    return peers, swarm, result


def test_peers_exchange_work_only_through_main_and_prs(harness):
    (harness.workdir / "given.txt").write_text("given\n")
    probe = "git branch --format='%(refname:short)' | tr '\\n' ' '; cat given.txt"
    scripts = {
        "w1": [commit("a.txt", "one"), INTEGRATE],
        "w2": [shell(probe), {"delay": 0.8, **commit("b.txt", "two")}, INTEGRATE,
               shell("git merge -q --no-edit main && cat a.txt"), INTEGRATE],
    }
    peers, swarm, result = separate_run(harness, scripts)
    first, _, stale, merged, accepted = outputs(harness.clients["w2"])
    assert "main w2 given" in first and "w1" not in first
    assert "stale" in stale and "one" in merged and "merged PR" in accepted
    assert (harness.workdir / "a.txt").exists() and (harness.workdir / "b.txt").exists()
    assert result["merges"] == 2 and result["failures"] == []
    assert not peers.root.exists()  # cleaned up


def test_conflicts_and_unmerged_prs_cross_workspaces(harness):
    scripts = {
        "w1": [commit("same.txt", "one"), INTEGRATE],
        "w2": [{"delay": 0.6, **commit("same.txt", "two")}, call("pr_open", title="mine"),
               shell("git merge --no-edit main"),
               shell("echo both > same.txt && git commit -qam r"), INTEGRATE],
    }
    _, _, result = separate_run(harness, scripts)
    assert "CONFLICT" in outputs(harness.clients["w2"])[2]
    assert (harness.workdir / "same.txt").read_text() == "both\n"
    assert result["merges"] == 2


def test_one_unreachable_peer_does_not_undo_a_merge(harness):
    class Flaky(LocalPeers):
        async def start(self, *args):
            environments = await super().start(*args)

            async def fail(local, remote):
                if "transfer" in remote and self.broken:
                    raise OSError("container gone")
                await asyncio.to_thread(remote_copy, local, remote)

            environments["w2"].put_file = fail
            return environments

    def remote_copy(local, remote):
        shutil.copyfile(local, remote)

    peers = Flaky()
    peers.broken = False

    def break_then_integrate(request):
        peers.broken = True
        return INTEGRATE

    scripts = {"w1": [commit("a.txt", "one"), break_then_integrate]}
    _, result = harness.run(
        condition(workspace="separate"), scripts,
        config=settings(harness.root, horizon_sec=2.5), peers=peers,
    )
    assert result["merges"] == 1 and (harness.workdir / "a.txt").exists()
    assert harness.log.of("publish_failed")[0]["worker"] == "w2"


def test_separate_workspaces_with_nothing_to_submit(harness):
    _, _, result = separate_run(harness, {"w1": [INTEGRATE]})
    assert "nothing to submit" in outputs(harness.clients["w1"])[0]


def test_peers_are_closed_when_setup_fails(harness):
    closed = []

    class Broken(LocalPeers):
        async def start(self, *args):
            raise RuntimeError("no docker")

        async def close(self):
            closed.append(True)

    with pytest.raises(RuntimeError, match="no docker"):
        harness.run(condition(workspace="separate"), peers=Broken())
    assert closed
    with pytest.raises(ValueError, match="peer provider"):
        harness.swarm(condition(workspace="separate"))


class Primary:
    async def exec(self, command, **kwargs):
        return ExecResult(0, "abc123\n")


def fake_docker(monkeypatch, fail=""):
    calls = []
    info = [{
        "Image": "sha256:img",
        "Config": {"Entrypoint": ["/init", "-v"], "Cmd": ["serve"], "Env": ["TASK=1"]},
        "HostConfig": {"NanoCpus": 2_000_000_000, "Memory": 1024, "NetworkMode": "default"},
        "NetworkSettings": {"Networks": {"task_default": {}}},
    }]

    async def docker(*args, timeout=600.0):
        calls.append(args)
        if args[0] == fail:
            return ExecResult(1, "", "boom")
        return ExecResult(0, json.dumps(info) if args[0] == "inspect" else f"c{len(calls)}\n")

    monkeypatch.setattr(separate, "docker", docker)
    return calls


def test_docker_peers_copy_the_task_container(monkeypatch):
    calls = fake_docker(monkeypatch)
    peers = DockerPeers()
    environments = asyncio.run(peers.start(Primary(), "/app", ["w1", "w2"]))
    assert list(environments) == ["w1", "w2"] and calls[0] == ("inspect", "abc123")
    run = " ".join(calls[1])
    for part in ["--cpus 2.0", "--memory 1024", "--network task_default", "--entrypoint /init",
                 "-e TASK=1", "sha256:img -v serve"]:
        assert part in run
    asyncio.run(peers.close())
    assert calls[-1][:3] == ("rm", "-f", "-v") and len(calls[-1]) == 5


@pytest.mark.parametrize("step", ["inspect", "run"])
def test_docker_failures_are_reported(monkeypatch, step):
    fake_docker(monkeypatch, fail=step)
    with pytest.raises(separate.GitError, match="boom"):
        asyncio.run(DockerPeers().start(Primary(), "/app", ["w1"]))


def test_docker_exec_enforces_the_timeout_inside_the_container(monkeypatch):
    calls = []

    async def docker(*args, timeout=600.0):
        calls.append(args)
        return ExecResult(137)

    monkeypatch.setattr(separate, "docker", docker)
    result = asyncio.run(DockerContainer("c").exec("sleep 9", cwd="/x", env={"A": "1"},
                                                   timeout=2))
    assert result.code == 124 and "timeout -s KILL 2" in calls[0][-1]
    assert calls[0][:5] == ("exec", "-w", "/x", "-e", "A=1")


# horizons, records and report -------------------------------------------------


def test_horizon_is_half_the_official_timeout(tmp_path):
    task = tmp_path / "tasks" / "alpha"
    task.mkdir(parents=True)
    (task / "task.toml").write_text("[agent]\ntimeout_sec = 2400.0\n")
    config = study()
    bench = replace(config.benchmark, tasks_dir=str(tmp_path / "tasks"),
                    harbor_command="no-such-harbor")
    adapter = TerminalBench(replace(config, benchmark=bench), CONFIGS / "communication.toml",
                            allow_paid_calls=False)
    asyncio.run(adapter.run_trial("alpha", config.conditions[0], tmp_path / "run", None))
    trial = json.loads((tmp_path / "run" / "artifacts" / "trial.json").read_text())
    assert trial["horizon_sec"] == 1200
    (task / "task.toml").write_text("")
    with pytest.raises(ConfigError, match="timeout"):
        adapter.horizon("alpha")


def test_records_carry_metrics_and_are_compared_with_full(tmp_path):
    (tmp_path / "analysis.md").write_text("x")
    config = study()
    swarm = replace(config.swarm, idle_timeout_sec=0.2, horizon_sec=1.5, horizon_fraction=None,
                    wall_limit_sec=20, reference_cost="")
    config = replace(config, swarm=swarm, rounds=1, pricing=Pricing(0, 0, 0),
                     model=ModelConfig(provider="scripted", model="m"))
    names = ["full_n4", "pr_only_n4"]
    asyncio.run(run_experiment(config, MockBenchmark(config, clients=script), tmp_path,
                               conditions=names, progress=lambda _: None))
    results = attach_metrics(tmp_path, config.name)
    assert {r["condition"] for r in results} == set(names)
    assert all(r["success"] and r["communication"]["sent"]["prs_opened"] for r in results)
    stored = json.loads(next(tmp_path.glob("results/reproduction/*/result.json")).read_text())
    assert "communication" in stored and "path" not in stored
    analysis = analyse(config, attach_metrics(tmp_path, config.name))
    assert analysis["comparisons"][0]["against"] == "full_n4"
    assert analysis["conditions"]["pr_only_n4"]["behaviour"]["sent_direct"] == 0
    assert analysis["conditions"]["full_n4"]["behaviour"]["sent_direct"] > 0
    assert "gain" not in render(analysis) and "pp success" in render(analysis)


def test_cli_check_and_unfair_config(capsys):
    assert cli.main(["check"]) == 0
    assert "pr_only_n8: PR-only, n=8, separate" in capsys.readouterr().out
    assert cli.main(["check", "--config", str(CONFIGS / "experiment.toml")]) == 2
    assert cli.main(["mock", "--output", str(CONFIGS)]) == 2
