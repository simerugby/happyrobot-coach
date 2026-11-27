"""AI-ALPHA item 4, edge-call fixtures: an empty transcript, a hang-up on turn 1 and a call with no objection each
give a valid Tag or an explicit, logged skip, never a silent drop; a "no cause" reply reaches no mode and no window,
so the proposer is never handed an invented cause."""
import json
import unittest

from coach import contracts
from coach.brain import cluster, make_windows, tag
from coach.stubs import StubLLM
from tests.brain import fixtures as F

NO_CAUSE = {"triage": "simulator", "loss": "process", "stage": "none", "pivot_i": None, "code": "NONE",
            "note": "buyer ended before any agent failure"}


def empty():
    return F.record("e-empty", [], ended_by="buyer_walk")


def buyer_first_hangup():
    """The buyer hangs up on the first turn, before the agent speaks."""
    return contracts.validate("RunRecord", {
        "req_id": "e-hang0", "status": "ok", "ended_by": "buyer_walk", "t0": F.T0, "t1": F.T1,
        "turns": [{"i": 0, "role": "buyer", "text": "Not interested, do not call again.", "tool_calls": []}]})


def hangup_turn1():
    """The agent opens, the buyer hangs up on turn 1."""
    return F.record("e-hang1", ["Hi, this is Sam from Lanewise Logistics. Do you have a minute?",
                                "No. Goodbye."])


def no_objection():
    """A warm buyer who never objects; the agent never asks for the business and the call hits the cap."""
    return F.record("e-noobj", ["Hi, this is Sam from Lanewise Logistics, we cover regional loads.",
                                "Sounds useful, we ship about twenty loads a week.",
                                "Great, we have trucks in your lanes every day of the week.",
                                "Good to know. What happens next?",
                                "Happy to answer any other questions you might have.",
                                "I think that covers it."], ended_by="cap")


def stub_for(replies):
    """StubLLM fn: replies[req_id] is one reply (dict) or a list, one per attempt."""
    def fn(req):
        rid = req["messages"][0]["content"].split('req_id="', 1)[1].split('"', 1)[0]
        r = replies[rid]
        if isinstance(r, list):
            r = r[min(len(req["messages"]) // 2, len(r) - 1)]
        return json.dumps(r)
    return StubLLM(fn=fn)


class EdgeCalls(unittest.TestCase):
    def assert_tag_or_skip(self, recs, tags, log):
        """Every input call ends as exactly one valid Tag or one logged skip."""
        tagged = {t["req_id"] for t in tags}
        skipped = {e["req_id"] for e in log if e.get("event") == "skipped"}
        self.assertEqual(tagged | skipped, {r["req_id"] for r in recs})
        self.assertEqual(tagged & skipped, set())
        for t in tags:
            contracts.validate("Tag", t)
        self.assertEqual([e for e in log if e.get("event") in ("unreadable", "llm_error")], [])

    def test_empty_transcript_is_an_explicit_skip_without_a_model_call(self):
        stub, log = stub_for({}), []
        self.assertEqual(tag([empty()], F.TAXONOMY, llm_fn=stub.complete, log=log), [])
        self.assertEqual(stub.calls, [])
        self.assertEqual([(e["event"], e["req_id"], e["reason"]) for e in log], [("skipped", "e-empty", "no_turns")])

    def test_hangup_before_the_agent_speaks_is_an_explicit_skip(self):
        stub, log = stub_for({}), []
        self.assertEqual(tag([buyer_first_hangup()], F.TAXONOMY, llm_fn=stub.complete, log=log), [])
        self.assertEqual(stub.calls, [])
        self.assertEqual([(e["event"], e["reason"]) for e in log], [("skipped", "no_agent_turn")])

    def test_hangup_on_turn_1_with_no_cause_gives_a_valid_none_tag(self):
        stub = stub_for({"e-hang1": dict(NO_CAUSE, quote="No. Goodbye.")})
        tags = tag([hangup_turn1()], F.TAXONOMY, llm_fn=stub.complete)
        self.assertEqual([(t["triage"], t["code"], t["pivot_i"]) for t in tags], [("simulator", "NONE", None)])

    def test_hangup_on_turn_1_cannot_invent_a_pivot_on_the_buyer_turn(self):
        invented = {"triage": "agent", "loss": "process", "stage": "opener", "pivot_i": 1,
                    "code": "OTHER", "note": "invented", "quote": "No. Goodbye."}
        stub = stub_for({"e-hang1": [invented, dict(NO_CAUSE, quote="No. Goodbye.")]})
        tags = tag([hangup_turn1()], F.TAXONOMY, llm_fn=stub.complete)
        self.assertEqual(len(stub.calls), 2)
        self.assertIn("must be an agent turn", stub.calls[1]["req"]["messages"][-1]["content"])
        self.assertEqual(tags[0]["code"], "NONE")

    def test_call_with_no_objection_gives_a_valid_agent_tag(self):
        reply = {"triage": "agent", "loss": "process", "stage": "close", "pivot_i": 4, "code": "CLOSE_NO_ASK",
                 "note": "never asked for the business", "quote": "Happy to answer any other questions"}
        tags = tag([no_objection()], F.TAXONOMY, llm_fn=stub_for({"e-noobj": reply}).complete)
        self.assertEqual([(t["triage"], t["code"], t["pivot_i"]) for t in tags], [("agent", "CLOSE_NO_ASK", 4)])

    def test_every_edge_call_is_a_valid_tag_or_a_logged_skip_and_no_cause_reaches_no_mode(self):
        recs = [empty(), buyer_first_hangup(), hangup_turn1(), no_objection()]
        stub = stub_for({"e-hang1": dict(NO_CAUSE, quote="No. Goodbye."),
                         "e-noobj": dict(NO_CAUSE, quote="I think that covers it.")})
        log = []
        tags = tag(recs, F.TAXONOMY, llm_fn=stub.complete, log=log)
        self.assert_tag_or_skip(recs, tags, log)
        self.assertEqual(len(stub.calls), 2)  # the two skips cost no model call
        self.assertEqual(cluster(tags), [])
        self.assertEqual(make_windows(recs, tags), [])


if __name__ == "__main__":
    unittest.main()
