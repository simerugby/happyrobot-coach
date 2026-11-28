"""REVIEW-FINDINGS-NIGHT2 gate fixes: #3 ambiguity is a price question, #4 the hold follows the A/A band,
#1 every pre-registered archetype must be seen before a KEEP."""
import unittest

from coach.gate import decide, lock_report, robust_pick
from tests.gate.helpers import pair, prereg

ARCHS = ("a0", "a1", "a2", "a3")


def unpriced(pid, h, c, arch, world):
    """A pair whose sales carry no price (remark-only platform sale signals): outcome.py marks them ambiguous."""
    return pair(pid, h, c, arch=arch, world=world, champ_amb=bool(h), cand_amb=bool(c))


class AmbiguityIsAPriceQuestion(unittest.TestCase):
    def test_night2_3a_unpriced_sales_can_keep(self):
        # 120 pairs, every sale unpriced, candidate sells 35, champion 5: the old gate saw k=0, m=0 forever
        ps = []
        for i in range(120):
            a = ARCHS[i % 4]
            c = 1 if i < 35 else 0
            h = 1 if 35 <= i < 40 else 0
            ps.append(unpriced(f"p{i:03d}", h, c, a, f"{a}-w{i % 3}"))
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["k"], v["m"]), (35, 40))
        self.assertEqual(v["decision"], "KEEP")

    def test_night2_3b_killing_every_sale_is_harm(self):
        ps = [unpriced(f"p{i:03d}", 1, 0, ARCHS[i % 4], f"{ARCHS[i % 4]}-w{i % 3}") for i in range(40)]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "harm"))

    def test_night2_3c_extra_unpriced_sales_are_not_run_failures(self):
        ps = [pair(f"w{i:02d}", 0, 1, arch=ARCHS[i % 4], world=f"{ARCHS[i % 4]}-w{i % 3}") for i in range(12)]
        ps += [unpriced(f"u{i:02d}", 0, 1, ARCHS[i % 4], f"{ARCHS[i % 4]}-w{i % 3}") for i in range(12)]
        v = decide(ps, None, prereg(), None, 120)
        self.assertNotEqual(v["reason"], "guard:run_fail")
        self.assertEqual(v["decision"], "KEEP")

    def test_night2_3_revenue_guard_reads_priced_pairs_only(self):
        # the priced pairs show a revenue loss: the guard still fires on them
        ps = [pair(f"p{i:02d}", 1, 1, arch=ARCHS[i % 4], world=f"{ARCHS[i % 4]}-w{i % 3}", champ_rev=100,
                   cand_rev=10) for i in range(12)]
        ps += [unpriced(f"u{i:02d}", 0, 1, ARCHS[i % 4], f"{ARCHS[i % 4]}-w{i % 3}") for i in range(16)]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "guard:revenue"))

    def test_night2_3_lock_report_and_pick_score_unpriced_sales(self):
        ps = [unpriced(f"p{i:02d}", 0, 1 if i < 6 else 0, ARCHS[i % 4], f"w{i}") for i in range(10)]
        self.assertEqual(lock_report(ps)["n"], 10)
        self.assertAlmostEqual(lock_report(ps)["lift_pp"], 60.0)
        worse = [unpriced(f"q{i:02d}", 0, 1 if i < 2 else 0, ARCHS[i % 4], f"w{i}") for i in range(10)]
        self.assertEqual(robust_pick([{"id": "A", "pairs": ps, "words": 9}, {"id": "B", "pairs": worse,
                                                                             "words": 1}]), "A")


class HoldFollowsTheBand(unittest.TestCase):
    def test_night2_4_all_lost_archetype_under_a_wider_band_holds(self):
        ys = [pair(f"y{i:02d}", 0, 1, arch="Y", world=f"Y-w{i % 4}") for i in range(16)]
        xs = [pair(f"x{i:02d}", 1, 0, arch="X", world=f"X-w{i % 3}") for i in range(3)]
        aa = {"q95_net": {"X": 1.7320508075688774, "Y": 1.645}, "rev_half_band": 0.5, "F95": 0, "rho": 0.0,
              "disc_rate": 0.1, "pairs": 100}
        v = decide(ys + xs, aa, prereg(), None, 120)
        self.assertEqual((v["k"], v["m"]), (16, 19))
        self.assertNotEqual(v["decision"], "KEEP")
        self.assertEqual(decide(ys + xs, aa, prereg(n_max=19), None, 19)["decision"], "INCONCLUSIVE")


class ArchetypeCoverage(unittest.TestCase):
    def test_night2_1_no_keep_before_every_preregistered_archetype_is_seen(self):
        ps = [pair(f"p{i:02d}", 0, 1, arch=ARCHS[i % 3], world=f"{ARCHS[i % 3]}-w0") for i in range(24)]
        g = {"revenue": True, "archetypes": list(ARCHS)}
        self.assertEqual(decide(ps, None, prereg(guard=g), None, 120)["decision"], "CONTINUE")
        g = {"revenue": True, "archetypes": list(ARCHS[:3])}
        self.assertEqual(decide(ps, None, prereg(guard=g), None, 120)["decision"], "KEEP")


if __name__ == "__main__":
    unittest.main()
