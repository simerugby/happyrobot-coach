"""PANEL-SIM 2026-11-28 (C-09, C-13): every number the CHANGELOG shows is public-safe and falsifiable. A share
prints beside its count, a twin screen claims no lift, the A/A guard reads in net discordant pairs (never pp),
a twin LOCK claims no lift, and Claude's own prediction (repair, lift pp) never reaches the page."""
import copy
import json
import pathlib
import re
import shutil
import tempfile
import unittest

from coach import contracts as C
from coach.brain import cluster, make_windows, propose
from coach.gate import gate
from coach.ledger import changelog, render, sample
from coach.loop.loop import make_bundle
from coach.stubs import StubLLM
from tests.brain import fixtures as F
from tests.ledger.test_ledger import _rehash, _write_lines

PP = re.compile(r"\bpp\b")


def _card(**kw):
    c = {"card_id": "c1", "mode": "close", "share": 1.0, "cause": "CLOSE_NO_ASK",
         "op": {"op": "ADD", "text": "Ask for the booking."},
         "cited": [{"req_id": "r1", "i": 3, "quote": "Bye.", "archetype": "a"}],
         "predict": {"repair": 1, "lift_pp": 100}}
    c.update(kw)
    return c


class CardHead(unittest.TestCase):
    def test_share_prints_beside_its_count_and_no_prediction(self):
        head = render._card_head(_card(share=1 / 17 * 7, tagged={"k": 7, "n": 17}))
        self.assertIn("7 of 17 tagged agent-fault losses", head)
        for bad in ("%", "lift", "predicted", "repair"):
            self.assertNotIn(bad, head)
        self.assertIsNone(PP.search(head))

    def test_a_share_without_its_count_is_never_printed(self):
        head = render._card_head(_card(share=1.0))
        self.assertNotIn("100", head)
        self.assertNotIn("%", head)
        self.assertIn("count not recorded", head)
        self.assertNotIn("lift", head)


class Screen(unittest.TestCase):
    def test_twin_screen_reads_k_of_n_and_claims_no_lift(self):
        line = render._screen_line({"twin": {"repair": round(1 / 1, 4), "placebo": 0.0, "n": 1}})
        self.assertIn("1 of 1 tagged losses", line)
        self.assertIn("twin screen only, no lift claimed", line)
        line = render._screen_line({"twin": {"repair": round(13 / 43, 4), "placebo": 0.0, "n": 43}})
        self.assertIn("13 of 43 tagged losses", line)
        self.assertIsNone(PP.search(line))

    def test_placebo_shows_its_n_or_no_share(self):
        line = render._screen_line({"twin": {"repair": 0.5, "placebo": 0.25, "n": 8, "placebo_n": 8}})
        self.assertIn("placebo 2 of 8", line)
        line = render._screen_line({"twin": {"repair": 0.5, "placebo": 0.25, "n": 8}})
        self.assertIn("placebo count not recorded", line)
        self.assertNotIn("0.25", line)

    def test_a_rate_that_is_no_whole_count_is_never_rounded_into_one(self):
        line = render._screen_line({"twin": {"repair": 0.62, "placebo": 0.17, "n": 30}})  # 18.6 of 30
        self.assertNotIn("19 of 30", line)
        self.assertIn("rate 0.62 over 30 replays", line)
        self.assertIn("no lift claimed", line)


class AABand(unittest.TestCase):
    def aa(self, q95, hi):
        return {"candidate_id": "v0", "band": {"lo": -hi, "hi": hi},
                "aa": {"q95_net": q95, "rev_half_band": 0.0, "F95": 0, "rho": 0, "disc_rate": 0.0, "pairs": 120},
                "rates": {"select": 0.0, "per_arch": {}}}

    def test_default_guard_reads_in_net_pairs_with_its_source(self):
        self.assertEqual(render._Z95, gate.Z95)
        line = render._aa_line(self.aa({"x": gate.Z95, "y": gate.Z95}, gate.Z95))
        self.assertIsNone(PP.search(line))
        self.assertIn("net discordant pairs", line)
        self.assertIn("1.645·√m", line)
        self.assertIn("default", line)
        self.assertIn("of 120 A/A calls", line)

    def test_measured_guard_says_measured(self):
        line = render._aa_line(self.aa({"x": 2.1, "y": gate.Z95}, 2.1))
        self.assertIn("2.1·√m", line)
        self.assertIn("measured", line)
        self.assertNotIn("default", line)
        self.assertIsNone(PP.search(line))


class Lock(unittest.TestCase):
    def rec(self, engine):
        return {"kind": "LOCK", "engine": engine, "candidate_id": "c10",
                "lock": {"lift_pp": 18.4, "ci": [7.9, 28.6], "n": 72, "rate": 0.497, "v0_rate": 0.313}}

    def test_twin_lock_claims_no_lift(self):
        t = render._event_text(self.rec("twin"))
        self.assertIsNone(PP.search(t))
        self.assertNotIn("18.4", t)
        self.assertIn("no lift claimed", t)
        self.assertIn("n 72", t)

    def test_platform_lock_keeps_its_ci(self):
        t = render._event_text(self.rec("platform"))
        self.assertIn("18.4 pp, CI [7.9, 28.6], n 72", t)


class WholeChangelog(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="pubnum-"))
        self.recs = sample.build(self.tmp / "ledger.jsonl")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_prediction_or_bare_share_on_the_page(self):
        text = changelog(self.tmp / "ledger.jsonl")
        self.assertNotIn("predicted repair", text)
        self.assertNotIn("of agent-fault losses;", text)
        self.assertIsNone(re.search(r"\d+(\.\d+)?% of agent-fault", text))
        self.assertNotIn("twin repair", text)

    def test_a_twin_ledger_shows_no_pp_anywhere(self):
        recs = copy.deepcopy(self.recs)
        for r in recs:
            r["engine"] = "twin"
        _write_lines(self.tmp / "twin.jsonl", _rehash(recs))
        text = changelog(self.tmp / "twin.jsonl")
        self.assertNotIn("WARNING", text)
        self.assertIsNone(PP.search(text), [ln for ln in text.splitlines() if PP.search(ln)][:3])
        self.assertIn("twin screen only, no lift claimed", text)


class TaggedCount(unittest.TestCase):
    def test_card_contract_takes_a_count_and_refuses_k_over_n(self):
        C.validate("Card", _card(tagged={"k": 1, "n": 1}))
        self.assertTrue(C.errors("Card", _card(tagged={"k": 2, "n": 1})))
        self.assertTrue(C.errors("Card", _card(tagged={"k": 1})))

    def test_proposer_fills_the_count_behind_the_share(self):
        recs, tags = F.call_records(), F.call_tags()
        modes = cluster(tags, F.ARCHETYPE_OF)
        windows = make_windows(recs, tags, F.ARCHETYPE_OF)
        cards = propose(F.snapshot(), modes, windows, {"rounds": []},
                        llm_fn=StubLLM(fn=lambda req: json.dumps({"cards": F.eight_drafts()[:1]})).complete)
        c = cards[0]
        self.assertEqual(c["tagged"], {"k": 2, "n": 6})
        self.assertAlmostEqual(c["share"], c["tagged"]["k"] / c["tagged"]["n"])

    def test_a_bundle_sums_counts_over_one_denominator(self):
        a = _card(card_id="a", share=0.25, tagged={"k": 2, "n": 8})
        b = _card(card_id="b", share=0.5, tagged={"k": 4, "n": 8}, op={"op": "ADD", "text": "Read back."})
        paras = [{"type": "paragraph", "children": [{"text": "v0"}]}]
        apply = lambda p, op: p + [{"type": "paragraph", "children": [{"text": op["text"]}]}]  # noqa: E731
        self.assertEqual(make_bundle([a, b], paras, apply)["tagged"], {"k": 6, "n": 8})
        b["tagged"] = {"k": 1, "n": 9}
        self.assertNotIn("tagged", make_bundle([a, b], paras, apply))


if __name__ == "__main__":
    unittest.main()
