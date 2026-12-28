"""Fixed agent behaviour that uses every channel a condition offers. Not a result."""

from swarm_delegation.config import Condition
from swarm_delegation.llm import ScriptedClient


def script(condition: Condition):
    def client(worker: str) -> ScriptedClient:
        peers = condition.n_agents > 1
        steps: list[dict] = []
        if worker == "w1":
            if "board" in condition.channels:
                claim = {"type": "claim", "text": "I write answer.txt",
                         "deliverables": ["answer.txt"]}
                steps.append({"calls": [["board_post", claim]]})
            if "direct" in condition.channels and peers:
                steps.append({"calls": [["send_direct", {"to": "w2", "text": "check my PR"}],
                                        ["send_broadcast", {"text": "starting on answer.txt"}]]})
            command = "printf '42\\n' > answer.txt && git add -A && git commit -qm answer"
            steps.append({"calls": [["shell", {"command": command}]]})
            steps.append({"calls": [["pr_open", {"title": "add answer.txt"}]]})
            steps.append({"delay": 0.6, "calls": [["integrate", {"title": "add answer.txt"}]]})
        else:
            if "direct" in condition.channels and worker == "w2":
                steps.append({"delay": 0.2, "calls": [
                    ["send_direct", {"to": "w1", "text": "will do"}]]})
            comment = {"id": 1, "text": "answer.txt looks right"}
            steps.append({"delay": 0.4, "calls": [["pr_comment", comment]]})
        return ScriptedClient(steps)

    return client
