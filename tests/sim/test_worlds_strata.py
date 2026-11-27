"""L3 #44: every in-distribution split meets every level of each archetype axis (stratified), while the
splits stay archetype-disjoint and seeded."""
import itertools
import unittest

from coach.sim import worlds


def levels(ws, i):
    return {w["archetype"].split("/")[i] for w in ws}


class TestStrata(unittest.TestCase):
    def check(self, ws):
        sp = worlds.by_split(ws)
        inn = [w for s in ("TRAIN", "SELECT", "LOCK") for w in sp[s]]
        for i, axis in enumerate(worlds.ARCH_KEY):
            every = levels(inn, i)
            self.assertGreaterEqual(len(every), 2)
            for s in ("TRAIN", "SELECT", "LOCK"):
                self.assertEqual(levels(sp[s], i), every, f"{s} misses {axis} levels")
        arch = {s: {w["archetype"] for w in v} for s, v in sp.items()}
        for a, b in itertools.combinations(arch, 2):
            self.assertEqual(arch[a] & arch[b], set())
        self.assertEqual(worlds.leakage_scan(ws), [])

    def test_all_domains_are_stratified(self):
        self.check(worlds.load_worlds())

    def test_each_domain_alone_is_stratified(self):
        for d in ("b2b_supplier", "freight_carrier", "saas_outbound"):
            self.check(worlds.load_worlds(domains=[d]))

    def test_train_holds_the_cooperative_risk_averse_and_value_first_levels(self):
        tr = worlds.by_split(worlds.load_worlds())["TRAIN"]
        self.assertIn("cooperative", levels(tr, 0))
        self.assertTrue({"risk_averse", "value_first"} <= levels(tr, 1))

    def test_stratified_assign_is_a_latin_partition(self):
        counts = {f"{t}/{d}": 5 + (i * 7 + j * 3) % 4
                  for i, t in enumerate("abcd") for j, d in enumerate("wxyz")}
        out = worlds.assign(counts)
        self.assertEqual(out, worlds.assign(counts), "deterministic")
        for s in ("TRAIN", "SELECT", "LOCK"):
            mine = [a for a, v in out.items() if v == s]
            self.assertEqual({a.split("/")[0] for a in mine}, set("abcd"), s)
            self.assertEqual({a.split("/")[1] for a in mine}, set("wxyz"), s)

    def test_an_incomplete_grid_falls_back_to_the_greedy_fill(self):
        counts = {"a/w": 9, "a/x": 8, "b/w": 7}
        out = worlds.assign(counts)
        self.assertEqual(set(out), set(counts))
        self.assertEqual(set(out.values()), {"TRAIN", "SELECT", "LOCK"})


if __name__ == "__main__":
    unittest.main()
