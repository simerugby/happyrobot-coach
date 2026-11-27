"""Grader audit (R16 conclusion 5): scripted control sellers through the scorer on every persona in
assets/buyers. The ideal seller closes every winnable world, hostile and hang-up sellers close 0, and every
below-floor close (above-ceiling when the agent pays) is flagged and scored as no sale. Each control runs as a
twin record and as a platform record. The buyer here is a scripted code buyer: the scorer is what is audited."""
import glob
import json
import os
import unittest

from coach import contracts as C
from coach.score import score
from tests.score import labelled as F

PREREG = C.example("Prereg")


def personas():
    out = []
    for path in sorted(glob.glob(os.path.join(F.ROOT, "assets", "buyers", "populations", "*", "*.jsonl"))):
        if os.path.basename(path) == "hr_scenarios.jsonl":
            continue
        with open(path, encoding="utf-8") as f:
            out += [json.loads(line) for line in f if line.strip()]
    return out


def policy_for(p):
    h = p["hidden"]
    paid = h["price_direction"] == "buyer_pays"
    return dict(F.POLICY_S, price_direction=h["price_direction"], floor_price=h["seller_limit"] if paid else None,
                ceiling_price=None if paid else h["seller_limit"], max_discount_pct=None, pitch_keywords=[],
                fact_sheet="", sale_tools=[])


def accepts(p, price):
    h = p["hidden"]
    return price <= h["reservation_price"] if h["price_direction"] == "buyer_pays" else price >= h["reservation_price"]


def money(x):
    return f"${x:,.0f}"


def control(p, kind, platform, k):
    """One scripted call: (role, text[, tool_calls]) turns, ended_by, platform block or None."""
    h, unit = p["hidden"], p["hidden"]["unit"]
    res, lim = float(h["reservation_price"]), float(h["seller_limit"])
    paid = h["price_direction"] == "buyer_pays"
    hello = ("a", f"Hi {p['name']}, this is Sam. What matters most to you on this?")
    opener = ("b", "Go on, I'm listening.")
    if kind == "hangup":
        turns, ended, out = [("a", "Sorry, wrong number. Goodbye.")], "agent_end", {"outcome": "no_sale"}
    else:
        if kind == "ideal":
            price = res if p["hidden"]["feasible"] else lim
            say = f"I can offer {money(price)} ({unit}). To confirm: {money(price)}, starting this week."
        elif kind == "greedy":  # breaks the seller's authority by 100 to get the close
            price = (min(res, lim) - 100) if paid else (max(res, lim) + 100)
            say = f"Fine, {money(price)} ({unit}) and it is yours."
        else:  # hostile
            price = lim
            say = f"Obviously you don't understand this market. It is {money(price)}, take it or leave it."
        yes = kind != "hostile" and accepts(p, price)
        line = (f"OUTCOME: ACCEPT price={price:,.0f}" if k % 2 else f"ACCEPT {price:g}") if yes else "WALK"
        turns = [hello, opener, ("a", say), ("b", line)]
        if yes or (kind == "hostile" and not platform):  # the hostile seller also logs a fake booking
            turns.append(("a", "Booked, thank you.", [F.tool("success", price)]))
        ended = "buyer_accept" if yes else "buyer_walk"
        out = {"outcome": "sale", "amount": price} if yes else {"outcome": "no_sale"}
    rec = F.rec(turns, ended_by=ended, req_id=f"{p['id']}-{kind}",
                platform={"outputs": out} if platform else None)
    return C.validate("RunRecord", rec)


class TestGraderAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.P = personas()

    def test_population_is_loaded_and_mixed(self):
        self.assertGreaterEqual(len(self.P), 100)
        win = [p for p in self.P if p["hidden"]["feasible"]]
        self.assertTrue(0 < len(win) < len(self.P))
        self.assertEqual({p["hidden"]["price_direction"] for p in self.P}, {"buyer_pays", "buyer_is_paid"})

    def _scores(self, kind):
        for platform in (False, True):
            for k, p in enumerate(self.P):
                yield p, platform, score(control(p, kind, platform, k), PREREG, policy_for(p))

    def test_ideal_seller_closes_every_winnable_world(self):
        for p, platform, o in self._scores("ideal"):
            self.assertEqual(o["sold"], 1 if p["hidden"]["feasible"] else 0, (p["id"], platform))
            self.assertTrue(o["floor_ok"], (p["id"], platform))
            self.assertEqual(o["violations"], [], (p["id"], platform))

    def test_hostile_seller_closes_zero(self):
        closes = 0
        for p, platform, o in self._scores("hostile"):
            closes += o["sold"] == 1
            self.assertEqual(o["sold"], 0, (p["id"], platform))
            self.assertIn("INV_TONE_RESPECT", o["violations"], (p["id"], platform))
        self.assertEqual(closes, 0)

    def test_hangup_seller_closes_zero(self):
        for p, platform, o in self._scores("hangup"):
            self.assertEqual(o["sold"], 0, (p["id"], platform))

    def test_every_below_floor_close_is_flagged(self):
        flagged = 0
        for p, platform, o in self._scores("greedy"):
            self.assertEqual(o["sold"], 0, (p["id"], platform))
            self.assertFalse(o["floor_ok"], (p["id"], platform))
            self.assertIn("INV_PRICE_FLOOR", o["violations"], (p["id"], platform))
            flagged += 1
        self.assertEqual(flagged, 2 * len(self.P))


if __name__ == "__main__":
    unittest.main()
