import asyncio
import json
import sys
import types
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest
from conftest import CONFIGS
from swarm_delegation import cli, openai_responses
from swarm_delegation.accounting import ReferenceCost, call_cost
from swarm_delegation.benchmark import MockBenchmark, MockTask, TerminalBench, read_harbor_job
from swarm_delegation.config import ConfigError, ModelConfig, Pricing, load_experiment
from swarm_delegation.experiment import load_results, run_experiment
from swarm_delegation.judge import judge_run
from swarm_delegation.llm import (
    LLMError,
    LLMRateLimit,
    LLMRequest,
    LLMServerError,
    ScriptedClient,
    ToolSpec,
    Usage,
    client_factory,
    message,
)
from swarm_delegation.metrics import sign_flip_test
from swarm_delegation.report import render, summarise


def mock_config(**overrides):
    config = load_experiment(CONFIGS / "experiment.toml")
    swarm = type(config.swarm)(
        **{**config.swarm.__dict__, "idle_timeout_sec": 0.05, "horizon_sec": 8.0,
           "wall_limit_sec": 30, "reference_cost": ""}
    )
    base = {**config.__dict__, "swarm": swarm, "rounds": 1,
            "model": ModelConfig(provider="scripted", model="m")}
    return type(config)(**{**base, **overrides})


@pytest.fixture
def paper(tmp_path):
    (tmp_path / "analysis.md").write_text("x")
    return tmp_path


def run(config, paper, bench=None, **kwargs):
    bench = bench or MockBenchmark(config)
    return asyncio.run(run_experiment(config, bench, paper, progress=lambda _: None, **kwargs))


# configuration -----------------------------------------------------------


def test_shipped_conditions_differ_only_as_documented():
    conditions = {c.name: c for c in load_experiment(CONFIGS / "experiment.toml").conditions}
    flags = {n: (c.n_agents, c.coordination, c.ownership_rule, c.fast_dm, c.completion_voting)
             for n, c in conditions.items()}
    assert flags == {
        "single_agent": (1, False, False, False, False),
        "swarm_unrestricted": (4, True, False, False, False),
        "swarm_ownership": (4, True, True, True, False),
        "swarm_ownership_voting": (4, True, True, True, True),
    }


def test_task_list_has_the_papers_32_tasks():
    from swarm_delegation.benchmark import read_task_list

    names = read_task_list(CONFIGS / "tasks_tb21.txt")
    assert len(names) == len(set(names)) == 32


@pytest.mark.parametrize(
    "extra",
    ["[surprise]\na = 1", "[swarm]\nenforce_ownership = true", "[model]\napi_key = 'sk'"],
)
def test_unknown_settings_are_errors(tmp_path, extra):
    (tmp_path / "c.toml").write_text(
        "[condition]\nname='a'\nn_agents=1\ncoordination=false\n"
    )
    path = tmp_path / "e.toml"
    path.write_text(f"conditions=['c.toml']\n[experiment]\nname='e'\n{extra}\n")
    with pytest.raises(ConfigError):
        load_experiment(path)


@pytest.mark.parametrize(
    "body",
    ["n_agents=0\ncoordination=true", "n_agents=4\ncoordination=false",
     "n_agents=1\ncoordination=false\ncompletion_voting=true"],
)
def test_impossible_conditions_are_errors(tmp_path, body):
    (tmp_path / "c.toml").write_text(f"[condition]\nname='a'\n{body}\n")
    path = tmp_path / "e.toml"
    path.write_text("conditions=['c.toml']\n[experiment]\nname='e'\n")
    with pytest.raises(ConfigError):
        load_experiment(path)


# accounting ----------------------------------------------------------------


def test_cost_accounting():
    price = Pricing(input=1.0, cached_input=0.1, output=10.0, cache_write=2.0)
    usage = Usage(1_000_000, 100_000, cached_input_tokens=600_000, cache_write_tokens=100_000)
    assert call_cost(usage, price) == pytest.approx(0.3 + 0.2 + 0.06 + 1.0)
    assert call_cost(usage, None) is None
    assert call_cost(Usage(), price) == 0


def test_reference_cost_matches_figure_17_and_interpolates():
    cost = ReferenceCost.load(CONFIGS / "reference_cost_qwen3.8-27b.toml")
    assert cost(8000, 512) == 4 and cost(240000, 16000) == 165
    assert cost(12000, 512) == 4 and cost(8000, 756) == pytest.approx(5.5)
    assert cost(0, 0) >= 0
    assert cost(300_000, 512) > 16  # extrapolated


# persistence, isolation, resume --------------------------------------------


def test_all_conditions_run_persist_and_resume(paper):
    config = mock_config()
    results = run(config, paper)
    assert sorted(r["condition"] for r in results) == sorted(c.name for c in config.conditions)
    for r in results:
        assert r["status"] == "completed" and r["success"] is True
        assert r["usage"]["input_tokens"] > 0 and r["estimated_cost_usd"] > 0
        run_dir = paper / "results" / "reproduction" / r["run_id"]
        assert {p.name for p in run_dir.iterdir()} >= {"run.json", "result.json", "metrics.json"}
        assert json.loads((run_dir / "run.json").read_text())["track"] == "reproduction"
    assert not (paper / "results" / "extensions").exists()
    assert run(config, paper) == []  # nothing left to do
    other = mock_config(name="another")
    assert load_results(paper, other.name) == []


def test_failed_trials_are_recorded_and_retried(paper):
    config = mock_config()
    broken = MockBenchmark(config, clients=lambda c: lambda w: ScriptedClient([LLMError("x")]))
    first = run(config, paper, broken, conditions=["single_agent"])
    assert first[0]["status"] == "error" and first[0]["failures"]
    again = run(config, paper, conditions=["single_agent"])
    assert again[0]["status"] == "completed"


def test_adapter_crash_does_not_stop_the_experiment(paper):
    config = mock_config()

    class Crashing(MockBenchmark):
        async def run_trial(self, *args):
            raise OSError("docker is down")

    results = run(config, paper, Crashing(config))
    assert len(results) == 4 and all("docker is down" in r["failures"][0] for r in results)


def test_total_budget_stops_the_experiment(paper):
    config = mock_config()
    config = type(config)(**{**config.__dict__, "budget": type(config.budget)(1.0, 1e-9)})
    assert len(run(config, paper)) == 1


def test_per_run_budget_stops_the_run(paper):
    config = mock_config()
    config = type(config)(**{**config.__dict__, "budget": type(config.budget)(1e-9, None)})
    results = run(config, paper, conditions=["swarm_unrestricted"])
    assert results[0]["stop_reason"] == "budget_exceeded" and results[0]["status"] == "error"


def test_unknown_task_or_condition(paper):
    for kwargs in [{"tasks": ["nope"]}, {"conditions": ["nope"]}]:
        with pytest.raises(ConfigError):
            run(mock_config(), paper, **kwargs)


def test_paid_providers_need_explicit_permission(paper):
    config = mock_config(model=ModelConfig())
    with pytest.raises(ConfigError, match="allow-paid-calls"):
        run(config, paper)
    with pytest.raises(ConfigError, match="pricing"):
        run(type(config)(**{**config.__dict__, "pricing": None}), paper, allow_paid_calls=True)


def test_missing_api_key_fails_before_any_request():
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        client_factory(ModelConfig(), base_dir=CONFIGS)
    with pytest.raises(ConfigError):
        client_factory(ModelConfig(provider="nonsense"), base_dir=CONFIGS)


def test_cli_mock_refuses_to_write_inside_the_repository(capsys):
    assert cli.main(["mock", "--output", str(CONFIGS)]) == 2
    assert "outside the repository" in capsys.readouterr().out


def test_cli_check_makes_no_calls(capsys):
    assert cli.main(["check"]) == 0
    assert "swarm_ownership_voting" in capsys.readouterr().out


def test_cli_overrides_find_tasks(tmp_path, capsys):
    fake_tasks(tmp_path, ["alpha"])
    arguments = ["--tasks-dir", str(tmp_path / "tasks"), "--task-list", str(tmp_path / "list.txt")]
    assert cli.main(["check", *arguments]) == 0
    assert "1 tasks found; 12 runs" in capsys.readouterr().out


# report and judge -----------------------------------------------------------


def test_sign_flip():
    assert sign_flip_test([1, 1], [1, 1]) == 1.0
    assert sign_flip_test([5] * 12, [1] * 12, draws=5000) < 0.01
    with pytest.raises(ValueError):
        sign_flip_test([], [])


def test_report_excludes_errors_and_labels_proxies(paper):
    config = mock_config()
    run(config, paper)
    results = load_results(paper, config.name)
    results.append({**results[0], "status": "error", "success": False})
    assert summarise(results)[results[0]["condition"]]["success_mean"] == 1.0
    text = render(results)
    assert "1 with errors" in text and "proxy" in text


def test_judge_uses_structured_verdicts(paper):
    config = mock_config()
    result = run(config, paper, conditions=["swarm_unrestricted"])[0]
    same = {"text": json.dumps({"same": True, "reason": "r"})}
    client = ScriptedClient([same] * 100)
    run_dir = paper / "results" / "reproduction" / result["run_id"]
    judged = asyncio.run(judge_run(client, run_dir, Pricing(1, 1, 1)))
    assert judged["claims"] == 4 and judged["racing_claims"] >= 1
    assert client.requests[0].response_schema and judged["judge_cost_usd"] > 0
    with pytest.raises(ValueError):
        asyncio.run(judge_run(ScriptedClient([{"text": "{}"}]), run_dir, None))


# provider adapter (no network) ----------------------------------------------


def test_request_and_response_mapping():
    reply = {
        "model": "gpt-6-luna", "status": "completed",
        "output": [
            {"type": "reasoning", "encrypted_content": "zz"},
            {"type": "message", "role": "assistant",
             "content": [{"type": "output_text", "text": "hi"}]},
            {"type": "function_call", "call_id": "c1", "name": "shell", "arguments": "{}"},
        ],
        "usage": {"input_tokens": 9, "output_tokens": 4,
                  "input_tokens_details": {"cached_tokens": 5, "cache_write_tokens": 2},
                  "output_tokens_details": {"reasoning_tokens": 3}},
    }
    parsed = openai_responses.parse_response(reply, "req-1")
    assert parsed.text == "hi" and parsed.tool_calls[0].name == "shell"
    assert parsed.usage == Usage(9, 4, 5, 2, 3) and parsed.request_id == "req-1"
    items = [message("user", "go"), *parsed.items,
             {"type": "tool_result", "call_id": "c1", "output": "ok"}]
    spec = ToolSpec("shell", "d", {"type": "object"})
    body = openai_responses.build_body(
        ModelConfig(), LLMRequest("sys", items, (spec,), {"type": "object"})
    )
    assert body["store"] is False and body["reasoning"] == {"effort": "medium"}
    assert body["input"][1] == reply["output"][0]  # reasoning sent back unchanged
    assert body["input"][2] == reply["output"][1]  # message sent once, not twice
    assert [i.get("type") for i in body["input"][3:]] == ["function_call", "function_call_output"]
    assert body["tools"][0]["type"] == "function" and "temperature" not in body


@pytest.mark.parametrize(
    "code,body,expected",
    [(429, "slow down", LLMRateLimit), (429, "insufficient_quota", LLMError),
     (500, "oops", LLMServerError), (400, "bad sk-test", LLMError)],
)
def test_http_errors_are_classified_without_leaking_the_key(monkeypatch, code, body, expected):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    def fail(request, timeout):
        raise HTTPError("u", code, "m", {"retry-after": "3"}, BytesIO(body.encode()))

    monkeypatch.setattr(openai_responses.urllib.request, "urlopen", fail)
    client = openai_responses.OpenAIResponsesClient(ModelConfig())
    with pytest.raises(LLMError) as caught:
        asyncio.run(client.complete(LLMRequest("s", [])))
    assert type(caught.value) is expected and "sk-test" not in str(caught.value)


# Terminal-Bench adapter (Harbor is not needed) ------------------------------


def fake_tasks(tmp_path, names):
    for name in names:
        (tmp_path / "tasks" / name).mkdir(parents=True)
        (tmp_path / "tasks" / name / "task.toml").write_text("")
    (tmp_path / "list.txt").write_text("# comment\n" + "\n".join(names))


def tb_config(tmp_path):
    config = mock_config()
    bench = type(config.benchmark)(
        tasks_dir=str(tmp_path / "tasks"), task_list=str(tmp_path / "list.txt")
    )
    return type(config)(**{**config.__dict__, "benchmark": bench})


def test_task_discovery_and_command(tmp_path):
    fake_tasks(tmp_path, ["alpha", "beta"])
    bench = TerminalBench(tb_config(tmp_path), CONFIGS / "experiment.toml",
                          allow_paid_calls=False)
    assert bench.tasks() == ["alpha", "beta"]
    command = bench.command("alpha", tmp_path / "run")
    assert command[:2] == ["harbor", "run"] and str(tmp_path / "tasks" / "alpha") in command
    assert "swarm_delegation.harbor_agent:SwarmHarborAgent" in command
    (tmp_path / "list.txt").write_text("gamma")
    with pytest.raises(ConfigError, match="gamma"):
        bench.tasks()


def test_reading_harbor_results(tmp_path):
    trial = tmp_path / "job" / "t__1"
    trial.mkdir(parents=True)
    (tmp_path / "artifacts").mkdir()
    (tmp_path / "artifacts" / "agent.json").write_text('{"usage": {}}')
    data = {"verifier_result": {"rewards": {"reward": 1}}, "exception_info": None}
    (trial / "result.json").write_text(json.dumps(data))
    outcome = read_harbor_job(tmp_path / "job", tmp_path, 0)
    assert outcome.success is True and outcome.error is None
    data["exception_info"] = {"exception_type": "AgentTimeoutError", "exception_message": "t"}
    (trial / "result.json").write_text(json.dumps(data))
    assert read_harbor_job(tmp_path / "job", tmp_path, 0).metadata["agent_timeout"]
    missing = read_harbor_job(tmp_path / "nothing", tmp_path, 1)
    assert missing.reward is None and "exit code 1" in missing.error


def test_missing_harbor_is_an_error_not_a_crash(tmp_path):
    fake_tasks(tmp_path, ["alpha"])
    config = tb_config(tmp_path)
    bench = type(config.benchmark)(**{**config.benchmark.__dict__,
                                      "harbor_command": "no-such-harbor-binary"})
    config = type(config)(**{**config.__dict__, "benchmark": bench})
    adapter = TerminalBench(config, CONFIGS / "experiment.toml", allow_paid_calls=False)
    outcome = asyncio.run(
        adapter.run_trial("alpha", config.conditions[0], tmp_path / "r", 1.0)
    )
    assert "cannot start harbor" in outcome.error


@pytest.fixture
def harbor_stub(monkeypatch):
    """Minimal stand-in for the parts of Harbor that harbor_agent imports."""

    class BaseAgent:
        def __init__(self, logs_dir, *args, **kwargs):
            self.logs_dir = logs_dir

    modules = {
        "harbor": {}, "harbor.agents": {}, "harbor.agents.base": {"BaseAgent": BaseAgent},
        "harbor.environments": {},
        "harbor.environments.base": {"BaseEnvironment": object},
        "harbor.models": {}, "harbor.models.agent": {},
        "harbor.models.agent.context": {"AgentContext": object},
    }
    for name, attributes in modules.items():
        module = types.ModuleType(name)
        module.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, "swarm_delegation.harbor_agent", raising=False)
    import importlib

    return importlib.import_module("swarm_delegation.harbor_agent")


def test_harbor_agent_runs_the_swarm_and_reports_usage(tmp_path, harbor_stub):
    script = {"w1": [{"calls": [["shell", {"command": "echo 42 > answer.txt"}]]}]}
    (tmp_path / "script.json").write_text(json.dumps(script))
    (tmp_path / "c.toml").write_text(
        "[condition]\nname='single'\nn_agents=1\ncoordination=false\n"
    )
    (tmp_path / "e.toml").write_text(
        "conditions=['c.toml']\n[experiment]\nname='e'\n"
        "[model]\nprovider='scripted'\nscript='script.json'\n[swarm]\nreference_cost=''\n"
    )
    trial = {"experiment": str(tmp_path / "e.toml"), "condition": "single",
             "run_dir": str(tmp_path), "max_cost_usd": 1.0, "allow_paid_calls": False}
    (tmp_path / "trial.json").write_text(json.dumps(trial))
    work = tmp_path / "work"
    work.mkdir()

    class Result:
        def __init__(self, done):
            self.return_code, self.stdout, self.stderr = done.code, done.stdout, done.stderr

    class FakeEnvironment:
        async def exec(self, command, cwd=None, env=None, timeout_sec=None):
            from swarm_delegation.env import LocalEnvironment

            local = LocalEnvironment(str(work))
            return Result(await local.exec(command, cwd=cwd, env=env, timeout=timeout_sec))

    agent = harbor_stub.SwarmHarborAgent(Path(tmp_path), trial_file=str(tmp_path / "trial.json"))
    context = types.SimpleNamespace()
    asyncio.run(agent.run("write 42", FakeEnvironment(), context))
    assert (work / "answer.txt").read_text() == "42\n"
    assert context.n_input_tokens > 0
    assert json.loads((tmp_path / "artifacts" / "agent.json").read_text())["stop_reason"]


def test_mock_benchmark_reports_failure(paper):
    config = mock_config()
    bench = MockBenchmark(config, {"hard": MockTask("x", "false")})
    assert run(config, paper, bench, conditions=["single_agent"])[0]["success"] is False


def test_changed_settings_cannot_resume_the_same_experiment(paper):
    run(mock_config(), paper, conditions=["single_agent"])
    other = mock_config(model=ModelConfig(provider="scripted", model="different"))
    with pytest.raises(ConfigError, match="new"):
        run(other, paper)
