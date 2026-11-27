"""Fixed-seed simulations: B03a, B04, B05 (simulated parts) and the S06 cross-check (CONTRACT L5).

Thresholds and trial counts are BENCHMARK-SPEC's, frozen. Seeds are fixed, so every number is reproducible.
"""
import random
import sys
import unittest

from coach.gate import sim

SEED = 7
TRIALS = 4000
_cache = {}


def run(effect, rho, n_max, arch_effects=None, guards=True):
    key = (effect, rho, n_max, tuple(sorted((arch_effects or {}).items())), guards)
    if key not in _cache:
        _cache[key] = sim.simulate(effect, 0.40, rho, n_max, TRIALS, SEED, arch_effects, guards=guards)
        r = _cache[key]
        print(f"\n  sim effect={effect:+.2f} rho={rho} n_max={n_max} arch={bool(arch_effects)} guards={guards}: "
              f"keep {r['keep_rate']:.4f}  mean pairs {r['mean_pairs']:.1f}  reasons {r['reasons']}",
              file=sys.stderr)
    return _cache[key]


# +10 overall, -30 in one of six archetypes (others +18): mean (5*18 - 30)/6 = +10
ARCH_HARM = {"a0": -0.30, "a1": 0.18, "a2": 0.18, "a3": 0.18, "a4": 0.18, "a5": 0.18}


class B03aFalseKeeps(unittest.TestCase):
    def test_null_rho_03(self):
        self.assertLessEqual(run(0.0, 0.3, 120)["keep_rate"], 0.010)

    def test_null_rho_05(self):
        self.assertLessEqual(run(0.0, 0.5, 120)["keep_rate"], 0.010)


class B04Power(unittest.TestCase):
    def test_plus20_kept_80pct(self):
        for rho in (0.3, 0.5):
            self.assertGreaterEqual(run(0.20, rho, 120)["keep_rate"], 0.80, rho)

    def test_minus10_never_kept(self):
        for rho in (0.3, 0.5):
            self.assertEqual(run(-0.10, rho, 120)["keep"], 0, rho)

    def test_plus10_reported(self):
        r = run(0.10, 0.5, 120)
        self.assertEqual(r["trials"], TRIALS)
        self.assertTrue(0.0 < r["keep_rate"] < 1.0)


class S06CrossCheck(unittest.TestCase):
    """40% base, rho 0.5, cap 200: false keep 1.2% +/- 0.7 pp; +20 mean pairs 56.8 +/- 15%.

    S06 simulated the bare sequential test (keep at L >= 20, k > m-k), so the cross-check runs it bare
    (guards=False). The full gate adds coverage and guards, which can only remove keeps: its false-keep
    rate must not exceed the bare test's, and its numbers are printed beside it.
    """

    def test_false_keep(self):
        bare = run(0.0, 0.5, 200, guards=False)
        self.assertTrue(0.005 <= bare["keep_rate"] <= 0.019, bare["keep_rate"])
        self.assertLessEqual(run(0.0, 0.5, 200)["keep_rate"], bare["keep_rate"])

    def test_plus20_mean_pairs(self):
        bare = run(0.20, 0.5, 200, guards=False)
        self.assertTrue(56.8 * 0.85 <= bare["mean_pairs"] <= 56.8 * 1.15, bare["mean_pairs"])
        self.assertGreaterEqual(run(0.20, 0.5, 200)["keep_rate"], 0.80)


class B05Guards(unittest.TestCase):
    def test_hidden_archetype_harm_rejected_90pct(self):
        for rho in (0.3, 0.5):
            r = run(0.10, rho, 120, ARCH_HARM)
            self.assertLessEqual(r["keep_rate"], 0.10, rho)

    def test_same_total_without_the_broken_class_is_kept_more(self):
        # control: the guard, not the total, is what rejects the edit above
        flat = run(0.10, 0.5, 120)
        harm = run(0.10, 0.5, 120, ARCH_HARM)
        self.assertLess(harm["keep_rate"], flat["keep_rate"])
        self.assertGreater(harm["reasons"].get("guard:archetype:a0", 0), 0)

    def test_swapped_arm_trips_sanity_100pct(self):
        r = sim.swap_trip_rate(0.40, 24, TRIALS, SEED, swapped=True)
        self.assertEqual(r, 1.0)
        self.assertLessEqual(sim.swap_trip_rate(0.40, 24, TRIALS, SEED, swapped=False), 0.001)

    def test_median_rule_matches_strategy(self):
        # STRATEGY §2: the median rule keeps a null edit 37-44% and a -10 pt edit 20-25%; +/- 5 pp
        null = sim.median_rule(0.0, 0.40, 10, TRIALS, SEED)
        harm = sim.median_rule(-0.10, 0.40, 10, TRIALS, SEED)
        print(f"\n  median rule: null keep {null:.4f}, -10 keep {harm:.4f} "
              f"(exact {sim.median_rule_exact(0.0, 0.40, 10):.4f}, {sim.median_rule_exact(-0.10, 0.40, 10):.4f})",
              file=sys.stderr)
        self.assertTrue(0.32 <= null <= 0.49, null)
        self.assertTrue(0.15 <= harm <= 0.30, harm)
        self.assertTrue(0.37 <= sim.median_rule_exact(0.0, 0.40, 10) <= 0.44)
        self.assertTrue(0.20 <= sim.median_rule_exact(-0.10, 0.40, 10) <= 0.25)


class SimulatorItself(unittest.TestCase):
    def test_same_seed_same_result(self):
        a = sim.simulate(0.2, 0.4, 0.5, 60, 50, 3)
        b = sim.simulate(0.2, 0.4, 0.5, 60, 50, 3)
        self.assertEqual(a, b)
        self.assertNotEqual(a, sim.simulate(0.2, 0.4, 0.5, 60, 50, 4))

    def test_fast_path_equals_decide_every_pair(self):
        """simulate() calls decide() only at L crossings and n_max; calling it after every pair is identical."""
        for eff in (0.0, 0.2, -0.1, 0.1):
            for seed in range(25):
                fast = sim.run_trial(random.Random(seed), eff, 0.4, 0.5, 80, None, every_pair=False)
                slow = sim.run_trial(random.Random(seed), eff, 0.4, 0.5, 80, None, every_pair=True)
                self.assertEqual(fast, slow, (eff, seed))

    def test_joint_cells_match_rho(self):
        p11, p10, p01 = sim.joint_cells(0.4, 0.6, 0.5)
        self.assertAlmostEqual(p11, 0.36)
        self.assertAlmostEqual(p10, 0.04)
        self.assertAlmostEqual(p01, 0.24)
        p11, p10, p01 = sim.joint_cells(0.4, 0.1, 0.9)  # infeasible rho is clipped to the Frechet bound
        self.assertAlmostEqual(p11, 0.1)
        self.assertGreaterEqual(min(p10, p01), 0.0)

    def test_bad_effect_refused(self):
        with self.assertRaises(ValueError):
            sim.simulate(20, 0.4, 0.5, 60, 10, 1)


if __name__ == "__main__":
    unittest.main()
