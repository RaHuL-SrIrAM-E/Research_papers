import asyncio
import json

import pytest
from conftest import INTEGRATE, after, call, commit, condition, settings, shell
from swarm_delegation.accounting import AdjustedClock
from swarm_delegation.llm import (
    LLMError,
    LLMRateLimit,
    RetryingClient,
    ScriptedClient,
    Usage,
)

SINGLE = dict(n_agents=1, coordination=False)


def tool_results(client):
    return [i["output"] for i in client.requests[-1].items if i["type"] == "tool_result"]


def test_single_agent_works_in_the_task_directory_and_stops(harness):
    scripts = {"w1": [call("write_file", path="a.txt", content="it's $HOME\n"),
                      call("read_file", path="a.txt")]}
    _, result = harness.run(condition(**SINGLE), scripts)
    assert result["stop_reason"] == "agent_finished"
    assert (harness.workdir / "a.txt").read_text() == "it's $HOME\n"
    client = harness.clients["w1"]
    assert "it's $HOME" in tool_results(client)[-1]
    assert [t.name for t in client.requests[0].tools] == ["shell", "read_file", "write_file"]


@pytest.mark.parametrize(
    "bad",
    [
        ["no_such_tool", {}],
        ["board_post", {}],  # not offered to a single agent
        ["shell", "{not json"],
        ["shell", {}],
        ["shell", {"command": "ls", "extra": 1}],
        ["read_file", {"path": "missing"}],
        ["write_file", {"path": "a", "content": 5}],
    ],
)
def test_bad_tool_calls_become_errors_for_the_model(harness, bad):
    _, result = harness.run(condition(**SINGLE), {"w1": [{"calls": [bad]}]})
    assert tool_results(harness.clients["w1"])[0].startswith("error:")
    assert result["failures"] == []


def test_tool_output_is_truncated_and_slow_tools_time_out(harness):
    config = settings(harness.root, tool_output_chars=100, tool_timeout_sec=0.2)
    scripts = {"w1": [shell("seq 1 1000"), shell("sleep 5")]}
    harness.run(condition(**SINGLE), scripts, config=config)
    first, second = tool_results(harness.clients["w1"])
    assert "omitted" in first and "timed out" in second


def test_agents_cannot_read_api_keys(harness, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret-value")
    harness.run(condition(**SINGLE), {"w1": [shell("env")]})
    assert "secret-value" not in tool_results(harness.clients["w1"])[0]


@pytest.mark.parametrize("flags", [{}, {"ownership_rule": True, "fast_dm": True}])
def test_without_voting_the_swarm_runs_to_the_time_limit(harness, flags):
    _, result = harness.run(condition(**flags), config=settings(harness.root, horizon_sec=0.6))
    assert result["stop_reason"] == "time_limit"
    assert len(harness.clients["w1"].requests) > 2  # woken by the idle timeout


def test_each_condition_gets_its_own_tools_and_prompt(harness, tmp_path):
    cond = condition(ownership_rule=True, fast_dm=True, completion_voting=True)
    harness.run(cond, config=settings(harness.root, horizon_sec=0.3))
    request = harness.clients["w1"].requests[0]
    assert "vote_done" in [t.name for t in request.tools]
    assert "Ownership rule" in request.system and "Completion voting" in request.system


def test_unrestricted_swarm_has_no_delegation_rules(harness):
    harness.run(condition(), config=settings(harness.root, horizon_sec=0.3))
    request = harness.clients["w1"].requests[0]
    assert "vote_done" not in [t.name for t in request.tools]
    assert "Ownership rule" not in request.system and "voting" not in request.system


def test_unanimous_vote_ends_the_run(harness):
    vote = call("vote_done")
    scripts = {
        "w1": [commit("a.txt", "x"), INTEGRATE, vote],
        "w2": [after(harness.log, "merge", vote)],
    }
    config = settings(harness.root, horizon_sec=120)
    _, result = harness.run(condition(completion_voting=True), scripts, config=config)
    assert result["stop_reason"] == "vote" and result["votes"] == 2
    assert result["adjusted_time_sec"] < config.horizon_sec


def test_vote_before_any_merge_is_refused(harness):
    scripts = {"w1": [call("vote_done")]}
    _, result = harness.run(condition(completion_voting=True), scripts)
    assert result["stop_reason"] == "time_limit" and result["votes"] == 0
    assert "no integrated contribution" in tool_results(harness.clients["w1"])[0]


def test_failed_worker_does_not_block_the_vote(harness):
    scripts = {
        "w1": [commit("a.txt", "x"), INTEGRATE, {"delay": 0.3, **call("vote_done")}],
        "w2": [LLMError("bad request")],
    }
    config = settings(harness.root, horizon_sec=120)
    _, result = harness.run(condition(completion_voting=True), scripts, config=config)
    assert result["stop_reason"] == "vote"
    assert result["workers"]["w2"]["status"] == "failed"
    assert "bad request" in result["failures"][0]


def test_all_workers_failing_is_reported(harness):
    scripts = {"w1": [LLMError("x")], "w2": [RuntimeError("y")]}
    _, result = harness.run(condition(), scripts)
    assert result["stop_reason"] == "all_workers_failed" and len(result["failures"]) == 2


def test_dm_arrives_after_a_shell_call_only_with_fast_dm(harness):
    for fast, expected in [(False, False), (True, True)]:
        scripts = {
            "w1": [call("send_direct", to="w2", text="stop, mine")],
            "w2": [after(harness.log, "message", shell("true"))],
        }
        harness.log.events.clear()
        config = settings(harness.root / f"{fast}", horizon_sec=120)
        (harness.root / f"{fast}" / "app").mkdir(parents=True)
        harness.run(condition(fast_dm=fast), scripts, config=config, finish=True)
        first = [e for e in harness.log.of("tool") if e["worker"] == "w2"][0]
        second_request = harness.clients["w2"].requests[1]
        outputs = [i["output"] for i in second_request.items if i["type"] == "tool_result"]
        assert ("stop, mine" in outputs[0]) is expected, first


def test_context_limit_and_step_limit_stop_a_worker(harness):
    big = {"usage": {"input_tokens": 900, "output_tokens": 1}, **shell("true")}
    config = settings(harness.root, max_context_tokens=500)
    _, result = harness.run(condition(**SINGLE), {"w1": [big]}, config=config)
    assert result["workers"]["w1"]["error"] == "context_limit"
    looping = [shell("true")] * 10
    config = settings(harness.root, max_steps_per_worker=3)
    harness.run(condition(**SINGLE), {"w1": looping}, config=config)
    assert len(harness.clients["w1"].requests) == 3


def test_wall_limit_abandons_a_hanging_call(harness):
    config = settings(harness.root, wall_limit_sec=0.3)
    _, result = harness.run(condition(**SINGLE), {"w1": [{"delay": 30}]}, config=config)
    assert result["stop_reason"] == "wall_limit"
    assert harness.log.of("llm_call_abandoned")


def test_cancelled_run_still_has_a_partial_result(harness):
    swarm = harness.swarm(condition(), {"w1": [{"delay": 30}], "w2": [{"delay": 30}]},
                          config=settings(harness.root))

    async def go():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(swarm.run("t"), 1.0)

    asyncio.run(go())
    assert swarm.result()["stop_reason"] == "cancelled"


def test_retries_then_gives_up():
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    def client(steps):
        return RetryingClient(ScriptedClient(steps), max_retries=2, sleep=sleep)

    limited = LLMRateLimit("429", retry_after=7)
    ok = asyncio.run(client([limited, {"text": "ok"}]).complete(_request()))
    assert ok.retries == 1 and 7 <= waits[0] < 9
    with pytest.raises(LLMRateLimit):
        asyncio.run(client([limited] * 3).complete(_request()))
    waits.clear()
    with pytest.raises(LLMError):
        asyncio.run(client([LLMError("bad")]).complete(_request()))
    assert waits == []  # not retryable


def _request():
    from swarm_delegation.llm import LLMRequest

    return LLMRequest("s", [])


def test_adjusted_clock_replaces_latency_with_the_reference_cost():
    now = [0.0]
    clock = AdjustedClock(2, lambda p, q: 3.0, now=lambda: now[0])
    now[0] = 100.0
    clock.charge(13.0, Usage(1, 1))  # slow call: 10 s given back, split over 2 agents
    assert clock.adjusted() == 95.0
    clock.charge(1.0, Usage(1, 1), tool_overlap=2.0)  # delta = 1 - 3 - 2 = -4
    assert clock.adjusted() == 97.0
    clock.charge(10_000.0, Usage(1, 1))
    assert clock.adjusted() == 0.0


def test_events_are_structured_and_redact_secrets(tmp_path):
    from swarm_delegation.events import EventLog

    log = EventLog(tmp_path / "e.jsonl", secrets=("hunter2",))
    log.log("x", text="key is hunter2")
    assert json.loads((tmp_path / "e.jsonl").read_text())["text"] == "key is ***"


def test_cut_off_reply_does_not_count_as_finishing(harness):
    cut_off = {"text": "partial", "status": "incomplete"}
    scripts = {"w1": [cut_off, call("write_file", path="a.txt", content="late")]}
    _, result = harness.run(condition(**SINGLE), scripts)
    assert (harness.workdir / "a.txt").read_text() == "late"
    assert result["stop_reason"] == "agent_finished"
