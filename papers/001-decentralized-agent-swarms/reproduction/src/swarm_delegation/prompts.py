"""Worker prompts. The paper publishes none (U1, U13): every line here is ours,
written from §6.2 and Table 10. Bump PROMPT_VERSION on any change.
"""

from .channels import coordination_text
from .config import Condition

PROMPT_VERSION = "1"

BASE = """You are {name}, an agent working in a command-line environment to complete a task.
Your working directory is {cwd}. Use the tools to inspect, implement and verify your work.
When the task is complete, reply without calling a tool."""

SWARM = """You are {name}, one of {n} equal agents ({peers}) working on the same task at the same \
time. There is no coordinator: find useful work, and do not wait to be told.

{workspace} Where the task refers to {workdir}, work on the same relative path \
in your worktree. Your changes reach the task directory only when you commit them and call \
`integrate`. If it reports that main has advanced, run `git merge main`, resolve conflicts, \
commit and call it again.

{coordination}
When you have nothing to do for now, reply without calling a tool; you will be woken."""

WORKSPACE = {
    "shared": "Your private Git worktree is {cwd}, on branch {name}. The task directory is "
    "{workdir}, where the branch `main` is checked out.",
    "separate": "You work in your own container, which no peer can see. Your private Git "
    "worktree is {cwd}, on branch {name}. {workdir} in your container holds the original task "
    "files and is not graded; `main` is checked out in the task directory of a separate grading "
    "environment.",
}

OWNERSHIP = """Ownership rule: the worker whose claim for a deliverable appeared first on the \
Board owns it and is its only writer. If a peer owns a deliverable, claim a different role and \
state which files you will not write. Test the owner's result and send failing cases to the \
owner by direct message; the owner makes the fix."""

FAST_DM = """Answer a direct question or coordination request before you resume your own work."""

VOTING = """Completion voting: when main fully meets the task and no distinct, unclaimed \
improvement is left, call `vote_done`, then wait for your peers instead of verifying again. A new \
integration into main cancels all votes. The run ends when every active worker has voted."""


def system_prompt(
    condition: Condition, name: str, peers: list[str], cwd: str, workdir: str
) -> str:
    if not condition.coordination:
        return BASE.format(name=name, cwd=cwd)
    workspace = WORKSPACE[condition.workspace].format(name=name, cwd=cwd, workdir=workdir)
    parts = [
        SWARM.format(
            name=name,
            n=condition.n_agents,
            peers=", ".join(peers) or "no peers",
            workdir=workdir,
            workspace=workspace,
            coordination=coordination_text(condition.channels),
        )
    ]
    if condition.ownership_rule:
        parts.append(OWNERSHIP)
    if condition.fast_dm:
        parts.append(FAST_DM)
    if condition.completion_voting:
        parts.append(VOTING)
    return "\n\n".join(parts)


KICKOFF = "Task:\n{instruction}"
CUT_OFF = "Your last reply hit the output limit and was cut off. Continue with shorter steps."
CONTINUE = "No new updates. The time limit has not been reached. Check the state and continue."
