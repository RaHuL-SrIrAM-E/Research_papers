import asyncio
import subprocess

import pytest
from conftest import INTEGRATE, commit, condition, settings, shell
from swarm_delegation.coordination import CoordinationError
from swarm_delegation.gitrepo import GitError, GitWorkspace
from swarm_delegation.verification import CommandVerifier


def git_workspace(harness, **kwargs):
    ws = GitWorkspace(
        harness.env, str(harness.workdir), str(harness.root / "state"), harness.log, **kwargs
    )
    asyncio.run(ws.setup(["w1", "w2"]))
    return ws


def change(harness, ws, worker, path, text):
    async def go():
        cwd = ws.worktrees[worker]
        result = await harness.env.exec(
            f"printf '{text}\\n' > {path} && git add -A && git commit -qm x", cwd=cwd
        )
        assert result.ok, result.output

    asyncio.run(go())


def integrate(ws, worker):
    return asyncio.run(ws.integrate(worker, "title"))


def test_merge_updates_the_task_directory(harness):
    (harness.workdir / "given.txt").write_text("given")
    ws = git_workspace(harness)
    change(harness, ws, "w1", "a.txt", "one")
    assert not (harness.workdir / "a.txt").exists()  # private until integrated
    assert integrate(ws, "w1").accepted
    assert (harness.workdir / "a.txt").read_text() == "one\n"


def test_stale_head_is_rejected_then_accepted_after_merging_main(harness):
    ws = git_workspace(harness)
    change(harness, ws, "w1", "a.txt", "one")
    change(harness, ws, "w2", "b.txt", "two")
    assert integrate(ws, "w1").accepted
    rejected = integrate(ws, "w2")
    assert not rejected.accepted and "stale" in rejected.reason
    asyncio.run(harness.env.exec("git merge -q --no-edit main", cwd=ws.worktrees["w2"]))
    assert integrate(ws, "w2").accepted
    assert (harness.workdir / "a.txt").exists() and (harness.workdir / "b.txt").exists()


def test_conflict_is_left_for_the_worker_to_resolve(harness):
    ws = git_workspace(harness)
    change(harness, ws, "w1", "same.txt", "one")
    change(harness, ws, "w2", "same.txt", "two")
    integrate(ws, "w1")
    cwd = ws.worktrees["w2"]
    merged = asyncio.run(harness.env.exec("git merge --no-edit main", cwd=cwd))
    assert not merged.ok and "CONFLICT" in merged.output
    assert (harness.workdir / "same.txt").read_text() == "one\n"
    asyncio.run(harness.env.exec("echo both > same.txt && git commit -qam r", cwd=cwd))
    assert integrate(ws, "w2").accepted


def test_concurrent_merges_are_serialized(harness):
    ws = git_workspace(harness)
    change(harness, ws, "w1", "a.txt", "one")
    change(harness, ws, "w2", "b.txt", "two")

    async def both():
        return await asyncio.gather(ws.integrate("w1", "a"), ws.integrate("w2", "b"))

    assert sorted(r.accepted for r in asyncio.run(both())) == [False, True]


def test_nothing_to_submit(harness):
    ws = git_workspace(harness)
    assert not integrate(ws, "w1").accepted
    with pytest.raises(CoordinationError):
        ws.get(99)


def test_direct_writes_block_the_merge_that_would_overwrite_them(harness):
    ws = git_workspace(harness)
    change(harness, ws, "w1", "a.txt", "merged")
    (harness.workdir / "a.txt").write_text("written directly")
    result = integrate(ws, "w1")
    assert not result.accepted and "task directory" in result.reason
    assert (harness.workdir / "a.txt").read_text() == "written directly"
    assert asyncio.run(ws.uncommitted())


def test_task_own_repository_and_large_files_are_left_alone(harness):
    project = harness.workdir / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    (project / "f").write_text("x")
    (harness.workdir / "big.bin").write_bytes(b"0" * 2_000_000)
    ws = git_workspace(harness, max_file_mb=1)
    listed = asyncio.run(harness.env.exec(f"git --git-dir={ws.repo} ls-files"))
    assert listed.stdout == ""
    assert not (harness.workdir / ".git").exists()


def test_root_is_refused(harness):
    with pytest.raises(GitError):
        GitWorkspace(harness.env, "/", "/tmp/x", harness.log)


@pytest.mark.parametrize("command,accepted", [("test -f a.txt", True), ("false", False)])
def test_verification_gates_the_merge(harness, command, accepted):
    ws = git_workspace(harness, verifier=CommandVerifier(command))
    change(harness, ws, "w1", "a.txt", "one")
    result = integrate(ws, "w1")
    assert result.accepted is accepted
    assert result.verification == ("passed" if accepted else "failed")
    assert (harness.workdir / "a.txt").exists() is accepted


def test_identical_work_by_two_authors_counts_as_a_duplicate(harness):
    scripts = {
        "w1": [commit("a.txt", "same"), INTEGRATE],
        "w2": [commit("a.txt", "same"), after(harness.log, "merge", INTEGRATE)],
    }
    _, result = harness.run(condition(), scripts, finish=True)
    assert result["duplicate_prs_proxy"] == 1 and result["prs"] == 2


def test_missing_git_without_install_command_fails(harness):
    swarm = harness.swarm(config=settings(harness.root))
    real = harness.env.exec

    async def no_git(command, **kwargs):
        if command == "command -v git":
            return await real("false")
        return await real(command, **kwargs)

    harness.env.exec = no_git
    with pytest.raises(RuntimeError, match="git is not available"):
        asyncio.run(swarm.run("t"))
    assert swarm.result()["stop_reason"] == "setup_failed"


def test_shell_tool_commits_are_not_delivered_without_integrate(harness):
    _, result = harness.run(condition(), {"w1": [commit("a.txt", "x"), shell("true")]},
                            finish=True)
    assert not (harness.workdir / "a.txt").exists() and result["merges"] == 0
