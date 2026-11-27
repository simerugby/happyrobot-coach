"""CONTRACT L6 packer: sends only windows of pivot +-3 turns and logs tokens."""
import re
import unittest

from coach import contracts
from coach.brain import cluster, make_windows, pack
from coach.brain import system as S
from tests.brain import fixtures as F


def agent_tag(req_id, pivot, code="CLOSE_NO_ASK"):
    return contracts.validate("Tag", {"req_id": req_id, "triage": "agent", "loss": "process", "stage": "close",
                                      "pivot_i": pivot, "code": code, "note": "n", "quote": "q"})


def tokens_in(text):
    return sorted(set(int(x) for x in re.findall(r"TOKEN-(\d\d)", text)))


class Windows(unittest.TestCase):
    def test_window_is_pivot_plus_minus_3(self):
        rec = F.long_record("w1", 20)
        w = make_windows([rec], [agent_tag("w1", 10)], {"w1": "prober"})
        self.assertEqual(len(w), 1)
        self.assertEqual([x["i"] for x in w[0]["turns"]], list(range(7, 14)))
        self.assertEqual(w[0]["archetype"], "prober")
        self.assertEqual(w[0]["mode"], "CLOSE_NO_ASK")

    def test_window_clips_at_both_ends(self):
        rec = F.long_record("w2", 6)
        self.assertEqual([x["i"] for x in make_windows([rec], [agent_tag("w2", 0)])[0]["turns"]], [0, 1, 2, 3])
        self.assertEqual([x["i"] for x in make_windows([rec], [agent_tag("w2", 4)])[0]["turns"]], [1, 2, 3, 4, 5])

    def test_only_agent_tags_with_a_pivot_make_windows(self):
        rec = F.long_record("w3", 10)
        un = contracts.validate("Tag", {"req_id": "w3", "triage": "unwinnable", "loss": "price", "stage": "none",
                                        "pivot_i": None, "code": "NONE", "note": "n", "quote": "q"})
        self.assertEqual(make_windows([rec], [un]), [])

    def test_window_turns_are_verbatim_copies(self):
        rec = F.long_record("w4", 12)
        w = make_windows([rec], [agent_tag("w4", 6)])[0]
        for x in w["turns"]:
            self.assertEqual(x["text"], rec["turns"][x["i"]]["text"])
            self.assertEqual(x["role"], rec["turns"][x["i"]]["role"])


class Pack(unittest.TestCase):
    def setUp(self):
        self.recs = [F.long_record("p1", 20), F.long_record("p2", 20)]
        self.tags = [agent_tag("p1", 10), agent_tag("p2", 2)]
        self.modes = cluster(self.tags, {"p1": "prober", "p2": "walker"})

    def test_pack_sends_only_the_windows(self):
        w = make_windows(self.recs, self.tags, {"p1": "prober", "p2": "walker"})
        msgs, tokens = pack(F.snapshot(), self.modes, w, {"rounds": []})
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["role"], "user")
        body = msgs[0]["content"]
        blocks = re.findall(r'<window req_id="(p\d)"[^>]*>(.*?)</window>', body, re.S)
        self.assertEqual({rid: tokens_in(b) for rid, b in blocks},
                         {"p1": list(range(7, 14)), "p2": list(range(0, 6))})
        self.assertNotIn("TOKEN-14 for p1", body)
        self.assertNotIn("TOKEN-06 for p2", body)

    def test_pack_clamps_a_window_that_carries_too_many_turns(self):
        fat = {"req_id": "p1", "archetype": "prober", "mode": "CLOSE_NO_ASK", "pivot_i": 10,
               "turns": [{"i": t["i"], "role": t["role"], "text": t["text"]} for t in self.recs[0]["turns"]]}
        msgs, _ = pack(F.snapshot(), self.modes, [fat], {})
        self.assertEqual(tokens_in(msgs[0]["content"]), list(range(7, 14)))

    def test_pack_logs_its_token_estimate(self):
        log = []
        w = make_windows(self.recs, self.tags)
        msgs, tokens = pack(F.snapshot(), self.modes, w, {}, log=log)
        entries = [e for e in log if e.get("event") == "packed"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["tokens"], tokens)
        self.assertEqual(entries[0]["windows"], 2)
        self.assertEqual(entries[0]["turns"], 7 + 6)
        expect = S.est_tokens(S.propose_system()) + S.est_tokens(msgs[0]["content"])
        self.assertEqual(tokens, expect)

    def test_pack_numbers_paragraphs_and_shows_variable_chips(self):
        msgs, _ = pack(F.snapshot(), self.modes, [], {})
        body = msgs[0]["content"]
        self.assertIn("[0] You are Sam, a sales agent for Lanewise Logistics calling ⟦var:inputs/company_name⟧.", body)
        self.assertIn("[3] Answer questions and be helpful.", body)
        self.assertNotIn("{{", body)

    def test_pack_carries_playbook_fixes_and_invariants_for_the_modes(self):
        msgs, _ = pack(F.snapshot(), self.modes, make_windows(self.recs, self.tags), {})
        body = msgs[0]["content"]
        self.assertIn("F_CLOSE_NO_ASK_1", body)
        self.assertIn("INV_PRICE_FLOOR", body)
        self.assertIn("Write up to 8 cards across at least 1 mode", body)
        self.assertIn("RESTRUCTURE is not allowed", body)

    def test_pack_never_shows_the_price_floor(self):
        msgs, _ = pack(F.snapshot(), self.modes, [], {}, facts="Standard plan 2400 per month.")
        self.assertIn("<facts>Standard plan 2400 per month.</facts>", msgs[0]["content"])
        self.assertNotIn("floor_price", msgs[0]["content"])

    def test_token_budget_drops_windows_from_the_end(self):
        w = make_windows(self.recs, self.tags)
        _, full = pack(F.snapshot(), self.modes, w, {})
        log = []
        msgs, cut = pack(F.snapshot(), self.modes, w, {}, max_tokens=full - 5, log=log)
        self.assertLess(cut, full)
        self.assertIn('req_id="p1"', msgs[0]["content"])
        self.assertNotIn('req_id="p2"', msgs[0]["content"])
        self.assertEqual([e for e in log if e["event"] == "packed"][0]["dropped"], 1)


if __name__ == "__main__":
    unittest.main()
