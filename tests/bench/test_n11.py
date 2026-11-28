"""bench/n11.py: the speed KPIs read from a run's transcripts and ledger, and the virtual-clock platform bench."""
import json
import os
import tempfile
import unittest

from bench import n11


def rec(rid, t0, t1, usage=None):
    return {"req_id": rid, "status": "ok", "turns": [], "ended_by": "buyer_walk",
            "t0": _iso(t0), "t1": _iso(t1),
            "usage": usage or {"in": 10, "out": 5, "cache_read": 30}}


def _iso(minutes):
    s = int(round(minutes * 60))
    return f"2026-11-28T10:{s // 60:02d}:{s % 60:02d}Z"


class Phases(unittest.TestCase):
    def test_phase_of_each_req_id_family(self):
        self.assertEqual(n11.phase_of("aa:p3:champion"), "aa")
        self.assertEqual(n11.phase_of("train-1134f6cf:frt-tr-01:0:abcdef123456"), "train")
        self.assertEqual(n11.phase_of("r1-race-s0:frt-tr-08:0:b1156f41f1c4"), "race")
        self.assertEqual(n11.phase_of("r2-placebo-s1:frt-tr-08:1:1134f6cf20a5"), "placebo")
        self.assertEqual(n11.phase_of("r1-bundle-card-8cb9+card-80a4:p12:candidate"), "gate")
        self.assertEqual(n11.phase_of("r3-card-d8ee:p4~1:champion"), "gate")
        self.assertEqual(n11.phase_of("lock-u1:x"), "other")

    def test_max_parallel_counts_distinct_keys_in_flight(self):
        serial = [rec("r1-race-s0:w1:0:aaa", 0, 2), rec("r1-race-s0:w2:0:aaa", 0, 3),
                  rec("r1-race-s0:w1:0:bbb", 3, 5)]                       # bbb starts as aaa ends
        self.assertEqual(n11.max_parallel(serial, n11.arm_hash), 1)
        par = serial + [rec("r1-race-s0:w2:0:ccc", 1, 4)]
        self.assertEqual(n11.max_parallel(par, n11.arm_hash), 2)


class Profile(unittest.TestCase):
    def test_profile_of_a_small_run(self):
        d = tempfile.mkdtemp(prefix="n11-prof-")
        os.makedirs(os.path.join(d, "transcripts"))
        recs = [rec("train-ab:w1:0:h0", 0, 2), rec("train-ab:w2:0:h0", 0, 4),            # last lost call at 4
                rec("r1-race-s0:w1:0:h1", 6, 8), rec("r1-race-s0:w1:0:h2", 6, 9),
                rec("r1-placebo-s0:w1:0:h0", 6, 10),
                rec("r1-card-x:p0:champion", 10, 15), rec("r1-card-x:p0:candidate", 10, 16)]
        for i, r in enumerate(recs):
            with open(os.path.join(d, "transcripts", f"{i}.json"), "w", encoding="utf-8") as f:
                json.dump(r, f)
        with open(os.path.join(d, "ledger.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"kind": "PREREG", "ts": _iso(0)}) + "\n")
            f.write(json.dumps({"kind": "VERDICT", "ts": _iso(20), "candidate_id": "card-x",
                                "verdict": {"decision": "KEEP", "pairs": 1}}) + "\n")
        p = n11.profile(d)
        self.assertEqual(p["all"]["n"], 7)
        self.assertEqual(p["race_parallel_arms"], 2)
        self.assertEqual(p["decisions_per_hour"], 3.0)                       # 1 verdict in 20 min
        r = p["rounds"][0]
        self.assertEqual((r["round"], r["lost_to_gated_min"], r["tag_propose_min"], r["race_min"], r["gate_min"]),
                         ("r1", 16.0, 2.0, 4.0, 10.0))
        self.assertEqual(p["all"]["cache_read_share"], 0.75)


class Model(unittest.TestCase):
    def test_makespan_and_the_per_arm_barrier(self):
        self.assertEqual(n11.makespan([3, 1, 1, 1], 2), 3)
        self.assertEqual(n11.makespan([2, 2, 2], 1), 6)
        arms = [[4, 1, 1], [4, 1, 1]]                      # two arm batches of 3 on 3 slots: 4 + 4
        self.assertEqual(sum(n11.makespan(a, 3) for a in arms), 8)
        self.assertEqual(n11.makespan([4, 4, 1, 1, 1, 1], 3), 4)   # one batch: the short ones fill slot 3


class Platform(unittest.TestCase):
    def test_platform_keeps_concurrency_runs_in_flight(self):
        a = n11.platform_e2e(4, pairs=8, polls=6, poll_s=5.0)
        b = n11.platform_e2e(8, pairs=8, polls=6, poll_s=5.0)
        self.assertEqual((a["runs"], a["ok"]), (16, 16))
        self.assertGreaterEqual(b["pairs_per_min"], 1.8 * a["pairs_per_min"])
        self.assertLessEqual(a["pairs_per_min"], a["ideal_pairs_per_min"])

    def test_gate_batches_never_beat_the_barrier_free_rate(self):
        small = n11.gate_batches(4, batch_pairs=2, n_pairs=8, lat_s=(60, 120), seed=1)
        one = n11.gate_batches(4, batch_pairs=8, n_pairs=8, lat_s=(60, 120), seed=1)
        self.assertEqual(small["ok"], 16)
        for m in (small, one):
            self.assertLessEqual(m["efficiency"], 1.1)            # poll lag rounds a little either way
        self.assertGreater(small["min_per_decision"], one["min_per_decision"])   # 4 barriers cost time


if __name__ == "__main__":
    unittest.main()
