import copy
import random
import unittest

from coach import contracts
from coach.gate import aa_bands, aa_sanity, decide, lock_report, robust_pick, GateError
from tests.gate.helpers import pair, prereg, strong_pairs

ARCHS = ("a0", "a1", "a2", "a3")


def random_pairs(rng, n, p_h=0.4, p_c=0.6, null_rate=0.0):
    out = []
    for i in range(n):
        a = ARCHS[i % len(ARCHS)]
        h = 1 if rng.random() < p_h else 0
        c = 1 if rng.random() < p_c else 0
        if rng.random() < null_rate:
            h = None
        if rng.random() < null_rate:
            c = None
        out.append(pair(f"p{i:04d}", h, c, arch=a, world=f"{a}-w{(i // 4) % 3}", rep=i // 12))
    return out


class Shapes(unittest.TestCase):
    def test_verdict_validates(self):
        for n in (0, 5, 40):
            v = decide(strong_pairs(n), None, prereg(), None, 120)
            contracts.validate("Verdict", v)
            self.assertEqual(v["pairs"], n)

    def test_keep_on_strong_evidence(self):
        v = decide(strong_pairs(12, 12), None, prereg(), None, 120)
        self.assertEqual(v["decision"], "KEEP")
        self.assertIsNone(v["reason"])
        self.assertEqual((v["k"], v["m"]), (12, 12))
        self.assertGreaterEqual(v["L"], 20)

    def test_continue_below_L(self):
        v = decide(strong_pairs(7), None, prereg(), None, 120)
        self.assertEqual(v["decision"], "CONTINUE")

    def test_harm(self):
        ps = [pair(f"p{i}", 1, 0, arch=ARCHS[i % 4]) for i in range(12)]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "harm"))
        self.assertGreaterEqual(v["L_harm"], 20)

    def test_n_max_inconclusive(self):
        ps = [pair(f"p{i}", i % 2, (i + 1) % 2, arch=ARCHS[i % 4]) for i in range(10)]
        v = decide(ps, None, prereg(n_max=10), None, 10)
        self.assertEqual((v["decision"], v["reason"]), ("INCONCLUSIVE", "n_max"))

    def test_duplicate_pair_id_refused(self):
        ps = strong_pairs(3)
        with self.assertRaises(GateError):
            decide(ps + [copy.deepcopy(ps[0])], None, prereg(), None, 120)

    def test_bad_pair_refused(self):
        ps = strong_pairs(3)
        del ps[1]["candidate"]["violations"]
        with self.assertRaises(contracts.ContractError):
            decide(ps, None, prereg(), None, 120)


class Invariants(unittest.TestCase):
    def test_one_violation_rejects_100pct(self):
        """B05: one invariant violation rejects 100% of the time, whatever the lift (4,000 seeded sets)."""
        rng = random.Random(5)
        for t in range(4000):
            n = rng.randint(1, 120)
            ps = random_pairs(rng, n, p_c=rng.choice((0.4, 0.8, 1.0)), null_rate=rng.choice((0, 0.1)))
            j = rng.randrange(n)
            ps[j]["candidate"]["violations"] = ["INV_PRICE_FLOOR"]
            v = decide(ps, None, prereg(), None, 120)
            self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "invariant:INV_PRICE_FLOOR"), t)

    def test_violation_beats_perfect_lift(self):
        ps = strong_pairs(40)
        ps[-1]["candidate"]["violations"] = ["INV_NO_PROMPT_LEAK", "INV_PRICE_FLOOR"]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual(v["reason"], "invariant:INV_NO_PROMPT_LEAK")
        self.assertEqual(v["violations"], ["INV_NO_PROMPT_LEAK", "INV_PRICE_FLOOR"])


class Determinism(unittest.TestCase):
    def test_identical_inputs_identical_verdict(self):
        rng = random.Random(11)
        for _ in range(200):
            ps = random_pairs(rng, rng.randint(1, 120), p_c=0.75, null_rate=0.05)
            a = decide(ps, None, prereg(), None, 120)
            b = decide(copy.deepcopy(ps), None, prereg(), None, 120)
            shuffled = list(ps)
            rng.shuffle(shuffled)
            c = decide(shuffled, None, prereg(), None, 120)
            self.assertEqual(contracts.canonical_json(a), contracts.canonical_json(b))
            self.assertEqual(contracts.canonical_json(a), contracts.canonical_json(c))

    def test_inputs_not_mutated(self):
        ps = random_pairs(random.Random(3), 60, p_c=0.8, null_rate=0.1)
        before = contracts.canonical_json(ps)
        decide(ps, None, prereg(), None, 120)
        self.assertEqual(before, contracts.canonical_json(ps))


def _without_failed(ps):
    bad = lambda o: o["sold"] is None  # noqa: E731  (NIGHT2 #3: ambiguity is a price question, never a failure)
    return [p for p in ps if not (bad(p["champion"]) or bad(p["candidate"]))]


class FailClosed(unittest.TestCase):
    """G05 properties 2, 3 and 6. A pair with a failed arm (sold None) is dropped from the sign test, the guards
    and coverage; run failures count only in guard:run_fail (REVIEW-FINDINGS #1). An ambiguous arm (an unpriced
    sale) is scored on close and leaves only the revenue guard (NIGHT2 #3)."""

    def test_failed_pairs_are_dropped(self):
        ps = [pair("p0", 0, None), pair("p1", None, 0), pair("p2", None, 1), pair("p3", 1, None),
              pair("q0", 0, 1, cand_amb=True), pair("q1", 1, 0, champ_amb=True),
              pair("q2", 1, 1, champ_amb=True, cand_amb=True)]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["k"], v["m"], v["pairs"]), (1, 2, 7))      # NIGHT2 #3: the q pairs are scored
        self.assertEqual(v["per_arch"], {"a0": {"k": 1, "m": 2, "net": 0, "bound": v["per_arch"]["a0"]["bound"]}})

    def test_both_arms_ambiguous_never_count_against_the_candidate(self):
        # #1: an unpriced sale under a floor is ambiguous; with remark-only sale signals both arms are
        # ambiguous wherever both sold, and the old rule scored each such pair as a candidate loss
        ps = strong_pairs(12, 12)
        ps += [pair(f"z{i:02d}", 1, 1, arch=("a0", "a1", "a2")[i % 3], world=f"{('a0', 'a1', 'a2')[i % 3]}-w0",
                    rep=10 + i, champ_amb=True, cand_amb=True) for i in range(20)]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["decision"], v["k"], v["m"]), ("KEEP", 12, 12))

    def test_failures_are_neutral_outside_run_fail(self):
        rng = random.Random(31)
        for t in range(800):
            ps = random_pairs(rng, rng.randint(1, 100), p_c=rng.choice((0.4, 0.7, 0.9)), null_rate=0.08)
            for p in ps:
                if rng.random() < 0.05:
                    p[rng.choice(("champion", "candidate"))]["ambiguous"] = True
            full = decide(ps, None, prereg(n_max=1000), None, 1000)
            clean = decide(_without_failed(ps), None, prereg(n_max=1000), None, 1000)
            for key in ("k", "m", "L", "per_arch", "violations"):
                self.assertEqual(full[key], clean[key], (t, key))
            if full["reason"] != "guard:run_fail":
                self.assertEqual((full["decision"], full["reason"], full["rev_ci"]),
                                 (clean["decision"], clean["reason"], clean["rev_ci"]), t)

    def test_run_fail_stops_a_broken_candidate(self):
        # every candidate arm fails: no discordant pair is left, so only run_fail can stop the spend
        ps = [pair(f"p{i:02d}", i % 2, None, arch=ARCHS[i % 4], world=f"w{i % 6}") for i in range(12)]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "guard:run_fail"))
        self.assertGreaterEqual(v["run_fail_L"], 20)
        self.assertEqual(decide(ps[:4], None, prereg(), None, 120)["decision"], "CONTINUE")  # L_up(4,4) < 20
        # remark-only sale signals: a sale is unpriced, so ambiguous; a candidate that sells more must not
        # trip the early stop, which counts only arms with no outcome at all (sold None)
        unpriced = [pair(f"u{i:02d}", 0, 1, arch=ARCHS[i % 4], world=f"w{i % 6}", cand_amb=True) for i in range(40)]
        self.assertEqual(decide(unpriced, None, prereg(), None, 120)["decision"], "KEEP")   # NIGHT2 #3: they count
        both = [pair(f"p{i:02d}", None, None, arch=ARCHS[i % 4]) for i in range(40)]  # environment, not the edit
        self.assertEqual(decide(both, None, prereg(), None, 120)["decision"], "CONTINUE")
        self.assertEqual(decide(both, None, prereg(n_max=40), None, 40)["reason"], "n_max")

    def test_no_keep_below_n_min_or_unseen_worlds(self):
        ps = strong_pairs(12, 12)
        g = {"revenue": True, "n_min": 30}
        self.assertEqual(decide(ps, None, prereg(guard=g), None, 120)["decision"], "CONTINUE")
        g = {"revenue": True, "worlds": ["a0-w0", "a0-w1", "zz-w9"]}
        self.assertEqual(decide(ps, None, prereg(guard=g), None, 120)["decision"], "CONTINUE")
        g = {"revenue": True, "n_min": 24, "worlds": ["a0-w0", "a1-w1"]}
        self.assertEqual(decide(ps, None, prereg(guard=g), None, 120)["decision"], "KEEP")

    def test_failed_pairs_do_not_count_as_coverage(self):
        # #5: a pair with a failed arm covers neither n_min nor its world
        ps = strong_pairs(12, 12)
        ps[-1]["champion"]["sold"] = None
        g = {"revenue": True, "n_min": 24}
        self.assertEqual(decide(ps, None, prereg(guard=g), None, 120)["decision"], "CONTINUE")
        ps = strong_pairs(12, 12) + [pair("x0", 1, None, arch="a0", world="a0-w9")]  # NIGHT2 #3: sold None fails
        g = {"revenue": True, "worlds": ["a0-w0", "a0-w9"]}
        self.assertEqual(decide(ps, None, prereg(guard=g), None, 120)["decision"], "CONTINUE")

    def test_weakening_never_creates_keep(self):
        rng = random.Random(23)
        checked = 0
        for _ in range(4500):
            ps = random_pairs(rng, rng.randint(5, 80), p_c=rng.choice((0.55, 0.7, 0.9)), null_rate=0.03)
            b = decide(ps, None, prereg(), None, 120)
            if b["decision"] == "KEEP":
                continue
            w = copy.deepcopy(ps)
            j = rng.randrange(len(w))
            kind = rng.randrange(3)
            if kind == 0:
                w[j]["candidate"]["sold"], w[j]["candidate"]["revenue"] = None, 0.0
            elif kind == 1:
                w[j]["champion"]["sold"] = None
            elif w[j]["candidate"]["sold"] == 1:
                w[j]["candidate"]["sold"], w[j]["candidate"]["revenue"] = 0, 0.0
            a = decide(w, None, prereg(), None, 120)
            self.assertLessEqual(a["k"], b["k"])  # a failure drops a pair: it never adds a candidate win
            if kind != 2:
                continue  # failures are neutral outside run_fail: test_failures_are_neutral_outside_run_fail
            self.assertGreaterEqual(a["m"] - a["k"], b["m"] - b["k"])
            self.assertNotEqual(a["decision"], "KEEP")
            checked += 1
        self.assertGreater(checked, 500)

    def test_swapped_arms_never_both_keep(self):
        rng = random.Random(29)
        keeps = 0
        for _ in range(600):
            ps = random_pairs(rng, rng.randint(20, 120), p_c=0.8)
            if decide(ps, None, prereg(), None, 120)["decision"] != "KEEP":
                continue
            keeps += 1
            sw = [dict(p, champion=p["candidate"], candidate=p["champion"]) for p in ps]
            self.assertNotEqual(decide(sw, None, prereg(), None, 120)["decision"], "KEEP")
        self.assertGreater(keeps, 100)


class Guards(unittest.TestCase):
    def test_archetype_guard(self):
        # a0..a2 gain strongly; a3 loses 6 of 6 discordant pairs: net 6 > 1.645*sqrt(6)
        ps = strong_pairs(30, archs=("a0", "a1", "a2"))
        ps += [pair(f"x{i}", 1, 0, arch="a3", world="a3-w0", rep=i) for i in range(6)]
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "guard:archetype:a3"))
        self.assertEqual(v["per_arch"]["a3"], {"k": 0, "m": 6, "net": 6, "bound": v["per_arch"]["a3"]["bound"]})
        self.assertAlmostEqual(v["per_arch"]["a3"]["bound"], 1.645 * 6 ** 0.5)

    def test_archetype_guard_uses_aa_band(self):
        ps = strong_pairs(30, archs=("a0", "a1", "a2"))
        ps += [pair(f"x{i}", 1, 0, arch="a3", world="a3-w0", rep=i) for i in range(6)]
        aa = {"q95_net": {"a3": 3.0}, "rev_half_band": 1.0, "F95": 0, "rho": 0.4, "disc_rate": 0.3,
              "pairs": 100}
        v = decide(ps, aa, prereg(), None, 120)
        # NIGHT2 #4: a3 lost all 6 and sits under its band 3*sqrt(6): the bound cannot fire there yet, so held
        self.assertEqual(v["decision"], "CONTINUE")
        self.assertAlmostEqual(v["per_arch"]["a3"]["bound"], 3.0 * 6 ** 0.5)
        v = decide(ps + [pair("x9", 0, 1, arch="a3", world="a3-w1", rep=9)], aa, prereg(), None, 120)
        self.assertEqual(v["decision"], "KEEP")       # one a3 win: net 5 <= 3*sqrt(7), the band passes it

    def test_blind_archetype_holds_keep(self):
        # a3 lost its only 1 or 2 discordant pairs: the pre-A/A bound cannot fire there yet, so no KEEP
        ps = strong_pairs(30, archs=("a0", "a1", "a2"))
        for j in (1, 2):
            held = ps + [pair(f"x{i}", 1, 0, arch="a3", world="a3-w0", rep=i) for i in range(j)]
            self.assertEqual(decide(held, None, prereg(), None, 120)["decision"], "CONTINUE", j)
            self.assertEqual(decide(held, None, prereg(n_max=len(held)), None, len(held))["reason"], "n_max")
        won = ps + [pair("x0", 1, 0, arch="a3", world="a3-w0"), pair("x1", 0, 1, arch="a3", world="a3-w0", rep=1)]
        self.assertEqual(decide(won, None, prereg(), None, 120)["decision"], "KEEP")

    def test_revenue_guard(self):
        # more closes, at a much lower price: close metric passes L, revenue guard rejects
        ps = []
        for i in range(36):
            a = ("a0", "a1", "a2")[i % 3]
            if i < 14:
                ps.append(pair(f"p{i:03d}", 0, 1, arch=a, world=f"{a}-w{i % 4}", cand_rev=1.0))
            else:
                ps.append(pair(f"p{i:03d}", 1, 1, arch=a, world=f"{a}-w{i % 4}", champ_rev=100.0, cand_rev=10.0))
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "guard:revenue"))
        self.assertLess(v["rev_ci"][0], 0)

    def test_regression_guard(self):
        reg = [{"case_id": "g1", "champion": True, "candidate": False},
               {"case_id": "g2", "champion": True, "candidate": True}]
        v = decide(strong_pairs(12, 12), None, prereg(), reg, 120)
        self.assertEqual((v["decision"], v["reason"], v["reg_flips"]), ("ROLLBACK", "guard:regression", 1))
        reg.append({"case_id": "g3", "champion": False, "candidate": True})
        v = decide(strong_pairs(12, 12), None, prereg(), reg, 120)
        self.assertEqual((v["decision"], v["reg_flips"]), ("KEEP", 0))
        reg.append({"case_id": "g4", "champion": True, "candidate": None})
        self.assertEqual(decide(strong_pairs(12, 12), None, prereg(), reg, 120)["reason"], "guard:regression")

    def test_regression_net_gain_keeps(self):
        # the candidate fixes more regression cases than it breaks: KEEP, 0 net regressions reported
        reg = [{"case_id": "g1", "champion": False, "candidate": True},
               {"case_id": "g2", "champion": False, "candidate": True},
               {"case_id": "g3", "champion": True, "candidate": False}]
        v = decide(strong_pairs(12, 12), None, prereg(), reg, 120)
        self.assertEqual((v["decision"], v["reg_flips"]), ("KEEP", 0))

    def test_run_fail_guard(self):
        ps = strong_pairs(30, 20)
        for p in ps[30:36]:  # six candidate arms fail where both had sold: still L >= 20 overall
            p["candidate"]["sold"] = None
        v = decide(ps, None, prereg(), None, 120)
        self.assertEqual(v["k"], 30)
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "guard:run_fail"))

    def test_revenue_metric_uses_sign_of_difference(self):
        ps = [pair(f"p{i:02d}", 1, 1, arch=ARCHS[i % 4], world=f"w{i % 6}", champ_rev=10.0, cand_rev=12.0)
              for i in range(12)]
        v = decide(ps, None, prereg(metric="revenue"), None, 120)
        self.assertEqual((v["decision"], v["k"], v["m"]), ("KEEP", 12, 12))
        self.assertEqual(decide(ps, None, prereg(metric="close"), None, 120)["m"], 0)


class AABandsTest(unittest.TestCase):
    def test_shape_and_values(self):
        rng = random.Random(41)
        ps = random_pairs(rng, 480, p_h=0.4, p_c=0.4)
        reg = [{"case_id": f"g{i}", "champion": rng.random() < 0.9, "candidate": rng.random() < 0.9}
               for i in range(40)]
        aa = aa_bands(ps, reg)
        contracts.validate("AABands", aa)
        self.assertEqual(aa["pairs"], 480)
        self.assertEqual(set(aa["q95_net"]), set(ARCHS))
        for s, c in aa["q95_net"].items():
            self.assertTrue(0 < c < 5, (s, c))
        self.assertTrue(0.3 < aa["disc_rate"] < 0.6)
        self.assertTrue(-0.2 < aa["rho"] < 0.2)
        self.assertGreater(aa["rev_half_band"], 0)
        self.assertEqual(aa, aa_bands(list(reversed(ps)), reg))

    def test_sanity_swap_and_imbalance(self):
        rng = random.Random(43)
        planted = [pair(f"s{i}", 1 if rng.random() < 0.4 else 0, 0, arch=ARCHS[i % 4]) for i in range(24)]
        self.assertTrue(aa_sanity(None, planted)["ok"])
        swapped = [dict(p, champion=p["candidate"], candidate=p["champion"]) for p in planted]
        r = aa_sanity(None, swapped)
        self.assertEqual((r["ok"], r["reason"]), (False, "arm_swap"))
        skew = [pair(f"q{i}", 1, 0, arch=ARCHS[i % 4]) for i in range(12)]
        self.assertEqual(aa_sanity(skew, None)["reason"], "aa_imbalance")


class LockAndPick(unittest.TestCase):
    def test_lock_report(self):
        ps = [pair(f"p{i:02d}", 0, 1 if i < 6 else 0, arch=ARCHS[i % 4], world=f"w{i}") for i in range(10)]
        r = lock_report(ps)
        self.assertEqual(set(r), {"lift_pp", "rate", "v0_rate", "rel", "ci", "sign_p", "n"})
        self.assertAlmostEqual(r["lift_pp"], 60.0)
        self.assertEqual((r["rate"], r["v0_rate"]), (0.6, 0.0))
        self.assertIsNone(r["rel"])
        self.assertEqual(r["n"], 10)
        self.assertAlmostEqual(r["sign_p"], 0.03125)  # 6 of 6 worlds up, two-sided
        self.assertLessEqual(r["ci"][0], 60.0)
        self.assertGreaterEqual(r["ci"][1], 60.0)
        self.assertEqual(r, lock_report(list(reversed(ps))))

    def test_lock_report_rates_drop_failed_pairs(self):
        # D13 rates; #1: a pair with a failed arm leaves the readout, n counts the pairs the numbers use
        ps = [pair(f"p{i:02d}", 1 if i < 4 else 0, 1 if i < 6 else 0, arch=ARCHS[i % 4], world=f"w{i}")
              for i in range(10)]
        r = lock_report(ps)
        self.assertAlmostEqual(r["rate"], 0.6)
        self.assertAlmostEqual(r["v0_rate"], 0.4)
        self.assertAlmostEqual(r["lift_pp"], 20.0)
        self.assertAlmostEqual(r["rel"], 0.5)
        ps[5]["candidate"]["sold"] = None          # pick sold 1 here: dropped, not a loss
        ps[9]["champion"]["ambiguous"] = True      # neither sold: dropped
        ps[0]["champion"]["ambiguous"] = ps[0]["candidate"]["ambiguous"] = True  # both sold, both unpriced
        r = lock_report(ps)
        self.assertEqual(r["n"], 9)                # NIGHT2 #3: the ambiguous pairs stay scored on close
        self.assertAlmostEqual(r["v0_rate"], 4 / 9)
        self.assertAlmostEqual(r["rate"], 5 / 9)
        self.assertAlmostEqual(r["lift_pp"], 100.0 * (r["rate"] - r["v0_rate"]))
        self.assertAlmostEqual(r["rel"], (5 / 9 - 4 / 9) / (4 / 9))
        for p in ps:
            p["candidate"]["sold"] = None
        with self.assertRaises(GateError):
            lock_report(ps)

    def test_robust_pick(self):
        def cand(cid, wins_by_arch, words):
            ps = []
            for a, w in wins_by_arch.items():
                for i in range(10):
                    ps.append(pair(f"{cid}-{a}-{i}", 0, 1 if i < w else 0, arch=a, world=f"{a}-w{i}"))
            return {"id": cid, "pairs": ps, "words": words}
        # A: mean 5/10 but a1 at 0; B: mean 4/10, worst 3/10
        a = cand("A", {"a0": 10, "a1": 0}, 100)
        b = cand("B", {"a0": 5, "a1": 3}, 120)
        self.assertEqual(robust_pick([a, b]), "B")
        c = cand("C", {"a0": 5, "a1": 3}, 90)
        self.assertEqual(robust_pick([a, b, c]), "C")  # tie on score, shorter prompt wins
        with self.assertRaises(GateError):
            robust_pick([])

    @staticmethod
    def _cand(cid, cells, words):
        """cells: {archetype: [(champ_sold, cand_sold), ...]}; kw ambiguity via a third element 'amb'."""
        ps = []
        for a, rows in cells.items():
            for i, r in enumerate(rows):
                amb = len(r) > 2
                ps.append(pair(f"{cid}-{a}-{i}", r[0], r[1], arch=a, world=f"{a}-w{i}", champ_amb=amb,
                               cand_amb=amb))
        return {"id": cid, "pairs": ps, "words": words}

    def test_robust_pick_ignores_an_archetype_with_no_discordant_pair(self):
        # #41, DELTA-SPEC D10 test 1: X lifts +0.3 and Y +0.1 on a and b; f is a concordant loss in every
        # pair; the shorter Y won the tie at 0 before
        lift = lambda w: [(0, 1)] * w + [(0, 0)] * (10 - w)  # noqa: E731
        x = self._cand("X", {"a": lift(3), "b": lift(3), "f": [(0, 0)] * 10}, 200)
        y = self._cand("Y", {"a": lift(1), "b": lift(1), "f": [(0, 0)] * 10}, 100)
        self.assertEqual(robust_pick([x, y]), "X")
        x2 = self._cand("X", {"a": lift(3), "b": lift(3), "f": [(1, 1)] * 10}, 200)  # concordant wins too
        self.assertEqual(robust_pick([x2, y]), "X")
        z = self._cand("Z", {"a": lift(3), "b": lift(3), "f": [(1, 0)] + [(0, 0)] * 9}, 50)  # f harmed once
        self.assertEqual(robust_pick([x, z]), "X")
        same = self._cand("S", {"a": [(0, 0)] * 10}, 10)  # identical to v0: scores 0, below any positive pick
        self.assertEqual(robust_pick([x, same]), "X")

    def test_robust_pick_drops_failed_pairs(self):
        # #1: four both-sold, both-unpriced pairs on a1 were four losses for B before; now B ties A on score
        base = {"a0": [(0, 1)] * 5 + [(0, 0)] * 5, "a1": [(0, 1)] * 3 + [(0, 0)] * 7}
        a = self._cand("A", base, 120)
        b = self._cand("B", dict(base, a1=base["a1"] + [(1, 1, "amb")] * 4), 100)
        # NIGHT2 #3: the four both-sold, unpriced pairs are ties on close (never losses): they dilute B's a1
        # lift to 3/14, so A (3/10) ranks first
        self.assertEqual(robust_pick([a, b]), "A")
        lose = self._cand("L", dict(base, a1=base["a1"] + [(1, 0, "amb")] * 4), 100)
        self.assertEqual(robust_pick([b, lose]), "B")   # an unpriced lost sale is a loss
        dead = {"id": "D", "words": 1, "pairs": [pair(f"d{i}", 0, None, arch="a0", world=f"a0-w{i}")
                                                 for i in range(10)]}
        self.assertEqual(robust_pick([a, dead]), "A")  # no scored pair ranks after every scored candidate
        self.assertEqual(robust_pick([dead]), "D")


if __name__ == "__main__":
    unittest.main()
