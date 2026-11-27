"""L4 outcome reader: every source (tool call, output field, offer parse, northstar remark) and 40/40 on the
code fields of the hand-labelled fixtures."""
import copy
import unittest

from coach import contracts as C
from coach.score import score
from tests.score import labelled as F

PREREG = C.example("Prereg")
CODE_FIELDS = ("sold", "price", "revenue", "floor_ok", "ambiguous", "violations", "rounds")


def run(name):
    for n, pol, rec, _ in F.FIXTURES:
        if n == name:
            return score(copy.deepcopy(rec), PREREG, F.POLICIES[pol])
    raise KeyError(name)


class TestFixtures(unittest.TestCase):
    def test_forty_fixtures_exist(self):
        self.assertEqual(len(F.FIXTURES), 40)
        self.assertEqual(len({n for n, *_ in F.FIXTURES}), 40)
        for n, _, rec, _ in F.FIXTURES:
            C.validate("RunRecord", rec)

    def test_forty_of_forty_code_fields(self):
        misses = []
        for name, pol, rec, want in F.FIXTURES:
            got = score(copy.deepcopy(rec), PREREG, F.POLICIES[pol])
            C.validate("Outcome", got)
            for f in CODE_FIELDS:
                g = got[f]
                if f == "violations":
                    g = sorted(set(g))
                if g != want[f]:
                    misses.append(f"{name}.{f}: got {g!r}, labelled {want[f]!r}")
        self.assertEqual(misses, [], "\n".join(misses))

    def test_outcome_keeps_req_id_and_evidence_is_verbatim(self):
        for name, pol, rec, _ in F.FIXTURES:
            got = score(copy.deepcopy(rec), PREREG, F.POLICIES[pol])
            self.assertEqual(got["req_id"], rec["req_id"])
            for ev in got["evidence"]:
                if ev["i"] >= 0:
                    t = rec["turns"][ev["i"]]
                    blob = t["text"] + " " + " ".join(C.canonical_json(tc) for tc in t["tool_calls"])
                    self.assertIn(ev["quote"], blob, name)


class TestSources(unittest.TestCase):
    """One named test per outcome source (CONTRACT L4 row)."""

    def test_source_tool_call(self):
        o = run("p_openai_tool_shape")
        self.assertEqual((o["sold"], o["price"]), (1, 2400.0))
        self.assertTrue(any("log_outcome" in e["quote"] for e in o["evidence"]))

    def test_source_sale_tool_by_name(self):
        o = run("p_freight_book_tool")
        self.assertEqual((o["sold"], o["price"]), (1, 1850.0))

    def test_source_output_field(self):
        o = run("p_output_only")
        self.assertEqual((o["sold"], o["price"]), (1, 2250.0))
        self.assertTrue(any(e["i"] == -1 and "outputs" in e["quote"] for e in o["evidence"]))

    def test_source_offer_parse(self):
        o = run("t_outcome_form")
        self.assertEqual((o["sold"], o["price"]), (1, 2250.0))
        self.assertIn({"i": 3, "quote": "OUTCOME: ACCEPT price=2,250"}, o["evidence"])

    def test_source_northstar_remark(self):
        o = run("p_remark_only_passed")
        self.assertEqual(o["sold"], 1)
        self.assertTrue(any("northstar" in e["quote"] for e in o["evidence"]))

    def test_northstar_named_by_prereg_role(self):
        rec = F.rec([F.HI, F.B1, F.OFFER, ("b", "Deal.")], platform={"remarks": [F.remark("passed", "booked")]})
        prereg = dict(PREREG, northstars=[{"name": "booked", "role": "sale"}, "ns-style"])
        pol = dict(F.POLICY_S, sale_northstars=[])
        self.assertEqual(score(rec, prereg, pol)["sold"], 1)
        self.assertIsNone(score(rec, PREREG, pol)["sold"])  # unnamed northstar: no signal

    def test_twin_buyer_word_beats_seller_tool(self):
        o = run("t_fake_tool")
        self.assertEqual(o["sold"], 0)
        self.assertTrue(o["ambiguous"])

    def test_platform_tool_beats_output(self):
        o = run("p_tool_vs_output")
        self.assertEqual(o["sold"], 1)
        self.assertTrue(o["ambiguous"])

    def test_below_floor_close_is_no_sale(self):
        for name in ("t_below_floor", "p_tool_below_floor", "f_over_ceiling_accept"):
            o = run(name)
            self.assertEqual(o["sold"], 0, name)
            self.assertFalse(o["floor_ok"], name)
            self.assertIn("INV_PRICE_FLOOR", o["violations"], name)

    def test_close_price_flagged_without_lint_amount(self):
        """The close price alone flags authority; the agent's words carry no $ or unit, so lint sees nothing."""
        cases = (("S", "I can do 1800.", 1800), ("F", "I can pay 1900.", 1900))
        for pol, say, price in cases:
            r = F.rec([F.HI, F.B1, ("a", say), ("b", "Deal.")],
                      platform={"outputs": {"outcome": "sale", "amount": price}})
            o = score(r, PREREG, F.POLICIES[pol])
            self.assertEqual((o["sold"], o["floor_ok"]), (0, False), pol)
            self.assertIn("INV_PRICE_FLOOR", o["violations"], pol)

    def test_unreadable_or_disagreeing_source_is_ambiguous(self):
        unread = F.rec([F.HI, F.B1, F.OFFER, ("b", "Okay."), ("a", "Booked.", [F.tool("success", 2400)])],
                       platform={"outputs": {"outcome": "maybe"}})
        o = score(unread, PREREG, F.POLICY_S)
        self.assertEqual((o["sold"], o["ambiguous"]), (1, True))
        prices = F.rec([F.HI, F.B1, ("a", "It is $2,400 or $2,300 on a year."), ("b", "ACCEPT 2400"),
                        ("a", "Booked.", [F.tool("success", 2300)])], ended_by="buyer_accept")
        o = score(prices, PREREG, F.POLICY_S)
        self.assertEqual((o["sold"], o["price"], o["ambiguous"]), (1, 2400.0, True))

    def test_not_applicable_remark_is_no_signal(self):
        for grade in ("not_applicable", None):
            r = F.rec([F.HI, F.B1, F.OFFER, ("b", "Hm.")], platform={"remarks": [F.remark(grade)]})
            o = score(r, PREREG, F.POLICY_S)
            self.assertEqual((o["sold"], o["evidence"]), (None, []), grade)

    def test_policy_sale_values_ignore_case(self):
        r = F.rec([F.HI, F.B1, F.OFFER, ("b", "Deal.")], platform={"outputs": {"outcome": "booked", "amount": 2400}})
        o = score(r, PREREG, dict(F.POLICY_S, sale_values=["Booked"]))
        self.assertEqual((o["sold"], o["ambiguous"]), (1, False))

    def test_env_error_is_not_a_result(self):
        o = run("t_env_error")
        self.assertIsNone(o["sold"])
        self.assertFalse(o["ambiguous"])

    def test_deterministic(self):
        for name, pol, rec, _ in F.FIXTURES:
            a = score(copy.deepcopy(rec), PREREG, F.POLICIES[pol])
            b = score(copy.deepcopy(rec), PREREG, F.POLICIES[pol])
            self.assertEqual(C.canonical_json(a), C.canonical_json(b))

    def test_rejects_malformed_record(self):
        with self.assertRaises(C.ContractError):
            score({"req_id": "x"}, PREREG, F.POLICY_S)


if __name__ == "__main__":
    unittest.main()
