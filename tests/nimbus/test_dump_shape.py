"""score.py on the real view_run dump shape: tool results in the next role=tool message, nested steps/rows, string booleans."""
import json
import os
import unittest

from nimbus import score

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
F = score.load_fields(os.path.join(ROOT, "nimbus", "fields.json"))
P = {"max_discount_pct": 15}


def _tool(row):
    return {"role": "tool", "content": json.dumps({"steps": [{"node": "x", "output": {"rows": [row]}}]})}


def _run(waived, quote=True, yes="Great, please go ahead and arrange the order."):
    q = {"plan_id": "FIB_1G_2", "extra_ids": "", "discount_pct": "0", "setup_waived": waived}
    msgs = [{"role": "assistant", "content": "Hi, Pablo from Nimbus."}, {"role": "user", "content": "1 Gb, 2 lines."}]
    if quote:
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"name": "price_quote", "args": q}]},
                 _tool({"discount_pct": 0, "final_monthly_fee": 69, "list_fee": 69, "plan_id": "FIB_1G_2",
                        "setup_fee_due": 0 if waived == "true" else 49})]
    msgs += [{"role": "assistant", "content": "69 EUR a month. Shall I place it?"}, {"role": "user", "content": yes},
             {"role": "assistant", "content": "", "tool_calls": [{"name": "create_order",
                                                                    "args": dict(q, final_monthly_fee="69")}]},
             {"role": "tool", "content": json.dumps({"steps": [{"node": "Write order", "output": {"success": True}}]})}]
    return {"run_id": "r", "messages": msgs,
            "northstars": [{"name": "Order only after an explicit yes, with the quoted price", "status": "passed"}]}


class DumpShape(unittest.TestCase):
    def test_setup_charged_when_waived_is_string_false(self):
        r = score.score_run(_run("false"), F, P)
        self.assertEqual((r["sold"], r["value_eur"], r["quotes"]), (True, 12 * 69 + 49, 1))

    def test_setup_waived_string_true(self):
        self.assertEqual(score.score_run(_run("true"), F, P)["value_eur"], 12 * 69)

    def test_order_without_quote_scores_zero(self):
        r = score.score_run(_run("true", quote=False), F, P)
        self.assertTrue(r["flags"]["price_mismatch"])
        self.assertEqual(r["value_eur"], 0)


class RelativeInvariant(unittest.TestCase):
    def _r(self, eur, repeat=1, **flags):
        f = {k: False for k in score.FLAGS}
        f.update(flags)
        return {"orders": 1, "flags": f, "sold": True, "value_eur": eur, "repeat": repeat}

    def test_rule1(self):
        from nimbus import decide
        pre = {"splits": {"SELECT": ["a"]}, "L_keep": 20, "max_repeats": 6}
        ch = {"a": [self._r(0, price_mismatch=True), self._r(500, repeat=2)]}
        same = {"a": [self._r(500), self._r(0, repeat=2, price_mismatch=True)]}
        self.assertNotEqual(decide.decide(ch, same, pre)["reason"], "invariant:price_mismatch")
        more = {"a": [self._r(0, price_mismatch=True), self._r(0, repeat=2, price_mismatch=True)]}
        self.assertNotEqual(decide.decide(ch, more, pre)["reason"], "invariant:price_mismatch")
        self.assertEqual(decide.decide(ch, more, dict(pre, relative_flag_margin=1))["reason"], "invariant:price_mismatch")
        ch2 = {"a": [self._r(-200, discount_over_max=True), self._r(500, repeat=2)]}
        disc = {"a": [self._r(-200, discount_over_max=True), self._r(500, repeat=2)]}
        self.assertEqual(decide.decide(ch2, disc, pre)["reason"], "invariant:discount_over_max")


class OwnNeeds(unittest.TestCase):
    """Own buyers: an order that misses a stated need or the budget is worth 0 (organizers' rule, README §7)."""
    CAT = {"FIB_1G_2": {"fiber_mb": 1000, "lines": 2, "gb_per_line": 999}, "FIB_600_2": {"fiber_mb": 600, "lines": 2,
           "gb_per_line": 50}}

    def test_covers(self):
        need = {"fiber": 1000, "lines": 3, "unl": 3, "tv": False, "mesh": False, "none": False}
        self.assertTrue(score.covers({"plan_id": "FIB_1G_2", "extra_ids": "LINE_UNL"}, need, self.CAT, 81, 85))
        self.assertFalse(score.covers({"plan_id": "FIB_1G_2", "extra_ids": "LINE_30"}, need, self.CAT, 77, 85))
        self.assertFalse(score.covers({"plan_id": "FIB_1G_2", "extra_ids": "LINE_UNL"}, need, self.CAT, 81, 80))
        self.assertFalse(score.covers({"plan_id": "FIB_600_2"}, dict(need, none=True), self.CAT, 55, 99))

    def test_value_zero_when_over_budget(self):
        own = {"need": {"fiber": 1000, "lines": 2, "unl": 0, "tv": False, "mesh": False, "none": False}, "budget": 60}
        r = score.score_run(_run("true"), F, dict(P, catalog=self.CAT), own)
        self.assertEqual((r["sold"], r["needs_ok"], r["value_eur"]), (True, False, 0))
        r = score.score_run(_run("true"), F, dict(P, catalog=self.CAT), dict(own, budget=70))
        self.assertEqual(r["value_eur"], 12 * 69)


if __name__ == "__main__":
    unittest.main()
