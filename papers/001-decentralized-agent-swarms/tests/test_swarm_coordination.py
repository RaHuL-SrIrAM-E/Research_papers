import pytest
from conftest import after, call, commit, condition
from swarm_delegation.coordination import CoordinationError, Hub, VoteTracker, normalise
from swarm_delegation.events import EventLog
from swarm_delegation.metrics import racing_claims


@pytest.fixture
def hub():
    return Hub(["w1", "w2", "w3"], EventLog(), board_view_limit=3)


def test_board_reaches_peers_not_author(hub):
    hub.post("w1", "fact", "tests live in /tests")
    assert hub.deliver("w1") == ""
    assert "tests live" in hub.deliver("w2")
    assert hub.deliver("w2") == ""  # delivered once


def test_board_view_is_bounded(hub):
    for i in range(10):
        hub.post("w1", "fact", f"entry {i}")
    view = hub.deliver("w2")
    assert "entry 9" in view and "entry 6" not in view
    assert hub.read_board("w3", limit=100).count("\n") == 2
    assert hub.read_board("w3", pattern="nothing") == "(no entries)"


@pytest.mark.parametrize(
    "kind,text,deliverables",
    [("gossip", "x", ()), ("fact", "  ", ()), ("claim", "mine", ()), ("claim", "mine", ("",))],
)
def test_invalid_posts_are_rejected(hub, kind, text, deliverables):
    with pytest.raises(CoordinationError):
        hub.post("w1", kind, text, deliverables)
    assert hub.board == []


def test_direct_and_broadcast(hub):
    hub.send("w1", "w2", "only you")
    hub.send("w3", None, "everyone")
    assert "only you" in hub.deliver("w2")
    to_w1 = hub.deliver("w1")
    assert "everyone" in to_w1 and "only you" not in to_w1
    for bad in ["w1", "w9"]:  # self and unknown
        with pytest.raises(CoordinationError):
            hub.send("w1", bad, "hi")


def test_direct_messages_come_first_and_can_be_delivered_alone(hub):
    hub.post("w1", "fact", "board item")
    hub.send("w1", "w2", "urgent")
    assert hub.deliver("w2", kinds=("dm",)) == "DM from w1: urgent"
    assert "board item" in hub.deliver("w2")


def test_first_claim_owns_the_deliverable(hub):
    hub.post("w1", "claim", "a", ("./out/a.txt",))
    hub.post("w2", "claim", "b", ("out/a.txt", "b.txt"))
    assert hub.owners == {"out/a.txt": "w1", "b.txt": "w2"}
    assert normalise("/app/x/../y") == "app/y"


def test_racing_needs_the_earlier_claim_to_be_unknown(hub):
    hub.post("w1", "claim", "a", ("a",), known=set())
    hub.post("w2", "claim", "a", ("a",), known=set())  # had not seen it: racing
    hub.deliver("w3")
    hub.post("w3", "claim", "a", ("a",), known=hub.inboxes["w3"].known_claims)
    hub.post("w1", "claim", "c", ("c",))  # different work
    assert racing_claims(hub.claims) == (1, 4)


def test_a_dm_makes_the_senders_claims_known(hub):
    claim = hub.post("w1", "claim", "a", ("a",))
    hub.send("w1", "w2", "I took a")
    hub.deliver("w2", kinds=("dm",))
    assert claim.id in hub.inboxes["w2"].known_claims


def test_vote_rules():
    votes = VoteTracker(EventLog())
    with pytest.raises(CoordinationError):
        votes.vote("w1")  # nothing integrated yet
    votes.integrated("abc")
    votes.vote("w1")
    assert not votes.passed({"w1", "w2"})
    assert votes.passed({"w1"})  # failed or stopped workers do not count
    assert not votes.passed(set())
    votes.integrated("def")  # a new integration resets all votes
    assert not votes.passed({"w1"})


def test_claims_are_advisory_under_the_ownership_rule(harness):
    """Table 10: the harness does not refuse a write to another worker's deliverable."""
    claim = call("board_post", type="claim", text="mine", deliverables=["a.txt"])
    scripts = {
        "w1": [claim],
        "w2": [after(harness.log, "claim", commit("a.txt", "w2")), call("integrate", title="t")],
    }
    cond = condition(ownership_rule=True, fast_dm=True)
    _, result = harness.run(cond, scripts, finish=True)
    assert (harness.workdir / "a.txt").read_text() == "w2\n"
    assert result["ownership_violations"] == 1
