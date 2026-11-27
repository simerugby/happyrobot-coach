"""CONTRACT L6 clusterer: exact counts per code, agent share, req_ids and archetypes; process losses first."""
import collections
import copy
import random
import unittest

from coach import contracts
from coach.brain import cluster


def t(req_id, code, triage="agent", loss="process"):
    return contracts.validate("Tag", {"req_id": req_id, "triage": triage, "loss": loss, "stage": "close",
                                      "pivot_i": 2 if triage == "agent" else None, "code": code,
                                      "note": "n", "quote": "q"})


class Cluster(unittest.TestCase):
    def setUp(self):
        self.tags = ([t(f"a{k}", "CLOSE_NO_ASK") for k in range(4)] + [t("a4", "CLOSE_NO_ASK", "unwinnable")]
                     + [t(f"b{k}", "NEG_BIG_EQUAL_CONCESSIONS", loss="price") for k in range(3)]
                     + [t(f"c{k}", "OBJ_MONOLOGUE", "simulator") for k in range(2)]
                     + [t(f"n{k}", "NONE", "unwinnable", "price") for k in range(4)])
        self.arch = {"a0": "prober", "a1": "walker", "a2": "prober", "a3": "skeptic", "a4": "walker",
                     "b0": "haggler", "b1": "haggler", "b2": "walker", "c0": "filler", "c1": "filler"}

    def test_counts_shares_ids_and_archetypes_are_exact(self):
        got = {c["code"]: c for c in cluster(self.tags, self.arch)}
        self.assertEqual(set(got), {"CLOSE_NO_ASK", "NEG_BIG_EQUAL_CONCESSIONS", "OBJ_MONOLOGUE"})
        self.assertEqual(got["CLOSE_NO_ASK"], {"code": "CLOSE_NO_ASK", "count": 5, "agent_share": 0.8,
                                               "req_ids": ["a0", "a1", "a2", "a3", "a4"],
                                               "archetypes": ["prober", "skeptic", "walker"]})
        self.assertEqual(got["NEG_BIG_EQUAL_CONCESSIONS"]["count"], 3)
        self.assertEqual(got["NEG_BIG_EQUAL_CONCESSIONS"]["agent_share"], 1.0)
        self.assertEqual(got["NEG_BIG_EQUAL_CONCESSIONS"]["archetypes"], ["haggler", "walker"])
        self.assertEqual(got["OBJ_MONOLOGUE"]["agent_share"], 0.0)
        self.assertEqual(set(got["CLOSE_NO_ASK"]), {"code", "count", "agent_share", "req_ids", "archetypes"})

    def test_rank_is_process_first_then_count_times_agent_share(self):
        order = [c["code"] for c in cluster(self.tags, self.arch)]
        self.assertEqual(order, ["CLOSE_NO_ASK", "OBJ_MONOLOGUE", "NEG_BIG_EQUAL_CONCESSIONS"])

    def test_without_an_archetype_map_archetypes_are_empty_and_counts_unchanged(self):
        got = cluster(self.tags)
        self.assertEqual(sum(c["count"] for c in got), 10)
        self.assertTrue(all(c["archetypes"] == [] for c in got))

    def test_archetype_map_may_be_a_function(self):
        got = cluster(self.tags, lambda rid: "x" if rid.startswith("a") else "y")
        self.assertEqual({c["code"]: c["archetypes"] for c in got}["CLOSE_NO_ASK"], ["x"])

    def test_input_is_not_mutated_and_output_is_deterministic(self):
        before = copy.deepcopy(self.tags)
        a = cluster(self.tags, self.arch)
        shuffled = list(self.tags)
        random.Random(3).shuffle(shuffled)
        self.assertEqual(cluster(shuffled, self.arch), a)
        self.assertEqual(self.tags, before)

    def test_counts_match_a_counter_on_500_random_tags(self):
        rng = random.Random(7)
        codes = ["CLOSE_NO_ASK", "OBJ_FOLD_FIRST_NO", "NEG_FLAT_NO", "PROC_LONG_TURNS", "NONE"]
        tags = [t(f"r{k}", rng.choice(codes), rng.choice(["agent", "simulator", "unwinnable"]),
                  rng.choice(["process", "price"])) for k in range(500)]
        want = collections.Counter(x["code"] for x in tags if x["code"] != "NONE")
        agents = collections.Counter(x["code"] for x in tags if x["code"] != "NONE" and x["triage"] == "agent")
        got = cluster(tags)
        self.assertEqual({c["code"]: c["count"] for c in got}, dict(want))
        for c in got:
            self.assertEqual(c["agent_share"], agents[c["code"]] / want[c["code"]])
            self.assertEqual(len(c["req_ids"]), c["count"])

    def test_invalid_tags_are_refused(self):
        with self.assertRaises(contracts.ContractError):
            cluster([{"req_id": "x", "code": "CLOSE_NO_ASK"}])


if __name__ == "__main__":
    unittest.main()
