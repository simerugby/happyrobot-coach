"""N1 (READINESS risks 1-2): the seller sheet states the terms a buyer's hard constraint needs, and a buyer is
feasible only when both its price and its constraint can be met (`feasible` checks terms, not only price)."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bench import suite  # noqa: E402
from coach import stubs  # noqa: E402

D = "freight_carrier"


def _personas():
    out = []
    for split in ("train", "validation", "ood"):
        with open(os.path.join(ROOT, "assets", "buyers", "populations", D, f"{split}.jsonl"), encoding="utf-8") as f:
            out += [json.loads(l) for l in f if l.strip()]
    return out


class SellerSheet(unittest.TestCase):
    def test_v0_and_strong_render_every_term_and_appointment(self):
        pack = suite._pack(D)
        self.assertTrue({"detention", "quick_pay", "appointment", "rate_con"} <= set(pack["terms"]))
        for kind in ("weak", "strong"):
            text = stubs.paragraphs_to_md(suite.read_prompt(f"seller_{kind}", D))
            for t in pack["terms"].values():
                self.assertIn(t, text, kind)
            for o in pack["offers"]:
                self.assertIn(o["delivery"][1:], text, (kind, o["id"]))

    def test_every_constraint_needs_a_stated_term_or_an_hours_bound(self):
        pack = suite._pack(D)
        for c in pack["constraints"]:
            self.assertTrue(c.get("needs") in pack["terms"] or "max_drive_hours" in c, c)

    def test_a_pack_without_terms_falls_back_to_tradeables(self):
        pack = dict(suite._pack("saas_outbound"))
        pack.pop("terms", None)
        v = suite.generate_mod().seller_vars(pack)
        for t in pack["tradeables"]:
            self.assertIn(t, v["terms"])


class Feasible(unittest.TestCase):
    def test_constraint_fits(self):
        g, pack = suite.generate_mod(), suite._pack(D)
        hours = next(c for c in pack["constraints"] if "max_drive_hours" in c)
        by = {o["id"]: o for o in pack["offers"]}
        self.assertEqual({i: g.constraint_fits(hours, o, pack) for i, o in by.items()},
                         {"L1": False, "L2": True, "L3": True, "L4": False})
        self.assertFalse(g.constraint_fits({"text": "x", "needs": "escrow"}, by["L1"], pack))
        self.assertTrue(g.constraint_fits("a plain string constraint", by["L1"], pack))

    def test_feasible_is_price_and_terms(self):
        g, pack = suite.generate_mod(), suite._pack(D)
        offers = {o["id"]: o for o in pack["offers"]}
        texts = {g.constraint_text(c): c for c in pack["constraints"]}
        ps = _personas()
        for p in ps:
            h = p["hidden"]
            self.assertEqual(h["price_feasible"], p["axes"]["floor"] != "infeasible", p["id"])
            fits = g.constraint_fits(texts[h["constraint"]], offers[p["need"]["offer_id"]], pack)
            self.assertTrue(fits, p["id"])          # the draw only takes constraints the load can meet
            self.assertEqual(h["feasible"], h["price_feasible"] and fits, p["id"])
            self.assertEqual(p["expected_outcome"], "ACCEPT" if h["feasible"] else "WALK", p["id"])
        self.assertLessEqual(sum(not p["hidden"]["feasible"] for p in ps) / len(ps), 0.17)


if __name__ == "__main__":
    unittest.main()
