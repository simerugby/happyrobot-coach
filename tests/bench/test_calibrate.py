"""bench/calibrate.py (N1): the pilot's per-seller close rates and walk reasons, and its dry run."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bench import calibrate  # noqa: E402


def _rec(rid, sold, reason=None, status="ok"):
    ref = {"name": "twin_referee", "arguments": {"decision": "ACCEPT" if sold else "WALK", "sold": int(sold),
                                                  "reason": reason, "veto": None}}
    return {"req_id": rid, "status": status, "turns": [{"role": "buyer", "text": "x", "tool_calls": [ref]}]}


def _q(arm, feasible=True):
    return {"arm": {"arm": arm}, "world": {"persona": {"hidden": {"feasible": feasible}}, "expect": "close"}}


class Summary(unittest.TestCase):
    def test_rates_reasons_and_targets(self):
        res = [(_q("seller_weak"), _rec("a", True)), (_q("seller_weak"), _rec("b", False, "no_fit")),
               (_q("seller_weak", False), _rec("c", False, "price")), (_q("seller_weak"), _rec("d", False, status="env_error")),
               (_q("seller_strong"), _rec("e", True)), (_q("seller_strong"), _rec("f", True))]
        s = calibrate.summarise(res, lambda rec: rec["turns"][-1]["tool_calls"][0]["arguments"]["sold"])
        w = s["seller_weak"]
        self.assertEqual((w["n"], w["ok"], w["closes"], w["feasible_n"], w["feasible_closes"]), (4, 3, 1, 2, 1))
        self.assertEqual(w["walk_reasons"], {"no_fit": 1, "price": 1})
        self.assertAlmostEqual(w["rate"], 1 / 3, places=3)
        self.assertFalse(w["in_target"])          # 33% is above the 5-20% band
        self.assertTrue(s["seller_strong"]["in_target"])

    def test_dry_run_writes_the_summary(self):
        d = tempfile.mkdtemp()
        self.assertEqual(calibrate.main(["--dry", "--out", d]), 0)
        with open(os.path.join(d, "calibration.json"), encoding="utf-8") as f:
            got = json.load(f)
        self.assertEqual(set(got["sellers"]), {"seller_weak", "seller_strong"})


if __name__ == "__main__":
    unittest.main()
