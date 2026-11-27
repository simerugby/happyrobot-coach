"""L3 worlds: load from assets/buyers, archetype-disjoint splits, leakage scan."""
import copy
import itertools
import unittest

from coach import contracts as C
from coach.sim import worlds


class TestWorlds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = worlds.load_worlds()

    def test_every_world_validates_and_the_bank_is_complete(self):
        self.assertEqual(len(self.ws), 180)
        for w in self.ws:
            self.assertEqual(C.errors("World", w), [], w["world_id"])
        self.assertEqual(len({w["world_id"] for w in self.ws}), 180)
        self.assertEqual(set(worlds.by_split(self.ws)), {"TRAIN", "SELECT", "LOCK", "OOD"})

    def test_splits_are_archetype_disjoint(self):
        arch = {s: {w["archetype"] for w in ws} for s, ws in worlds.by_split(self.ws).items()}
        for a, b in itertools.combinations(arch, 2):
            self.assertEqual(arch[a] & arch[b], set(), f"{a} and {b} share archetypes")
        for s in ("TRAIN", "SELECT", "LOCK"):
            self.assertGreaterEqual(len(arch[s]), 2, s)

    def test_split_sizes_follow_the_fractions_and_are_deterministic(self):
        sp = worlds.by_split(self.ws)
        n_in = sum(len(sp[s]) for s in ("TRAIN", "SELECT", "LOCK"))
        self.assertEqual(n_in, 135)
        self.assertEqual(len(sp["OOD"]), 45)
        for s, f in worlds.DEFAULT_FRACTIONS:
            self.assertLess(abs(len(sp[s]) / n_in - f), 0.08, s)
        again = worlds.load_worlds()
        self.assertEqual([(w["world_id"], w["split"]) for w in again], [(w["world_id"], w["split"]) for w in self.ws])

    def test_world_fields_come_from_the_record(self):
        w = next(w for w in self.ws if w["world_id"] == "frt-tr-01")
        self.assertEqual(w["hidden"]["reservation"], 1650.0)
        self.assertEqual(w["hidden"]["walk_turn"], 8)
        self.assertEqual(w["hidden"]["objections"], ["timing", "incumbent", "trust"])
        self.assertEqual(w["opening"], "Hey, calling about the load you posted. Still available?")
        self.assertEqual(w["expect"], "close")
        self.assertEqual(w["archetype"], "impatient/price_only")
        for x in self.ws:
            if not x["persona"]["hidden"]["feasible"]:
                self.assertEqual(x["expect"], "walk", x["world_id"])
        self.assertEqual(w["hash"], worlds.world_hash(w))

    def test_leakage_scan_finds_zero_shared_strings(self):
        self.assertEqual(worlds.leakage_scan(self.ws), [])

    def test_leakage_scan_catches_a_planted_string(self):
        ws = copy.deepcopy(self.ws)
        sp = worlds.by_split(ws)
        train_co = sp["TRAIN"][0]["persona"]["company"]["name"]
        sp["SELECT"][0]["persona"]["company"]["name"] = train_co
        hits = worlds.leakage_scan(ws)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["string"], train_co)
        self.assertEqual(set(hits[0]["splits"]), {"TRAIN", "SELECT"})

    def test_one_domain_still_has_three_disjoint_splits(self):
        ws = worlds.load_worlds(domains=["freight_carrier"])
        sp = worlds.by_split(ws)
        self.assertEqual(sum(len(v) for v in sp.values()), 60)
        arch = {s: {w["archetype"] for w in v} for s, v in sp.items()}
        for a, b in itertools.combinations(arch, 2):
            self.assertEqual(arch[a] & arch[b], set())
        self.assertEqual(worlds.leakage_scan(ws), [])


if __name__ == "__main__":
    unittest.main()
