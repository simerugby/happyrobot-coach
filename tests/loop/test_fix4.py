"""Fix round 4 (GAPS gap 1, gap 2): the b14-r2 stall and `bench --help`.

b14-r2 (runs/b14-r2): v0 closed 1 of 172 A/A calls, so the A/A held 1 discordant pair (rho 0, every band at the
1.645 floor) and a gate can end only at n_max. Tier C sized n_max at 120 on a 16-twin rate (36.5 conv/min); the
6-process cap measured 75 gate conversations in 17.18 min (4.37 conv/min, the next round's race in parallel),
so 120 pairs take 55 min and A/A (25) + prep (23) + gate (55) passed the 90-min box with no verdict.
Tier C now sizes n_max like tier B: what the measured twin rate fits in B_WINDOW_MIN (25) minutes."""
import os
import subprocess
import sys
import unittest
from unittest import mock

from coach.loop import planner

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TierCWindow(unittest.TestCase):
    def test_tier_c_gate_ends_inside_the_window_at_the_process_cap(self):
        with mock.patch.dict(os.environ, {"COACH_TWIN_PROCS": "6"}):
            p = planner.plan(0.5)
        self.assertEqual((p["tier"], p["engine"]), ("C", "twin"))
        ppm = planner.twin_pairs_per_min(6)
        self.assertLessEqual(p["n_max"] / ppm, planner.B_WINDOW_MIN)       # worst case: n_max pairs, no early stop
        self.assertLessEqual(p["n_max"] / ppm, 30)                          # GAPS gap 1: a verdict inside 30 min
        self.assertEqual(p["n_max"], 54)                                    # floor(25 * 4.37 / 2)

    def test_n_max_scales_with_the_cap_and_never_passes_tier_a(self):
        small, big = planner.plan(0.5, twin_procs=3), planner.plan(0.5, twin_procs=500)
        self.assertLess(small["n_max"], planner.plan(0.5, twin_procs=6)["n_max"])
        self.assertEqual(big["n_max"], planner.N_MAX_A)

    def test_measured_rate_is_the_b14_r2_gate(self):
        self.assertAlmostEqual(planner.twin_pairs_per_min(6), 75 / 17.18 / 2, places=2)

    def test_thresholds_unchanged(self):
        from coach import contracts
        self.assertEqual(contracts.L_KEEP, 20)
        self.assertEqual(planner.plan(5)["n_max"], 120)                     # tier A untouched

    def test_tier_c_iteration_cost_meets_b11(self):
        self.assertLessEqual(planner.plan(0.5, twin_procs=6)["cost"]["usd_per_iteration"], 2.00)


class BenchHelp(unittest.TestCase):
    def test_bench_help_exits_0_and_names_variant(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "coach.py"), "bench", "--help"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("variant", r.stdout)


class WatchAfterKeep(unittest.TestCase):
    """REVIEW-FINDINGS #7 #13: watch() runs after each KEEP (new champion vs the previous one)."""
    def test_keep_round_runs_watch(self):
        from tests.loop import helpers as H
        from tests.loop.test_loop import GOOD, always_keep
        coach, brain, ports = H.make(None, {1: [GOOD]}, n_max=60)
        ports.decide = always_keep([])
        coach.run(max_rounds=1)
        self.assertEqual(coach.verdicts[0]["decision"], "KEEP")
        self.assertIsNone(coach.watch_target)
        self.assertTrue(any(str(k).endswith("/verdict") for k in coach.journal.keys("watch-")),
                        "no watch verdict journaled after the KEEP")


class TierCClaims(unittest.TestCase):
    """REVIEW-FINDINGS #9 #51: tier C has no platform veto, so a twin-only KEEP never reaches production by
    itself: promotion is refused and the ledger says why (HUMAN_STEP)."""
    def test_tier_c_keep_is_not_promoted(self):
        from tests.loop import helpers as H
        from tests.loop.test_loop import GOOD, always_keep
        coach, brain, ports = H.make(None, {1: [GOOD]}, n_max=60, tier="C", auto_promote=True)
        ports.decide = always_keep([])
        before = ports.adapter.production()["main_id"]
        coach.run(max_rounds=1)
        self.assertEqual(coach.verdicts[0]["decision"], "KEEP")
        self.assertEqual(ports.adapter.production()["main_id"], before)
        self.assertFalse([ln for ln in ports.ledger.lines if ln["kind"] == "PROMOTE"])
        steps = [ln for ln in ports.ledger.lines if ln["kind"] == "HUMAN_STEP"]
        self.assertTrue(steps and "#9" in steps[0]["note"])

    def test_tier_a_keep_still_promotes(self):
        from tests.loop import helpers as H
        from tests.loop.test_loop import GOOD, always_keep
        coach, brain, ports = H.make(None, {1: [GOOD]}, n_max=60, tier="A", auto_promote=True)
        ports.decide = always_keep([])
        coach.run(max_rounds=1)
        self.assertTrue([ln for ln in ports.ledger.lines if ln["kind"] in ("PROMOTE", "HUMAN_STEP")
                         and "#9" not in (ln.get("note") or "")])


class Hints(unittest.TestCase):
    """GAPS gap 5: team8-live rounds/hints.json reaches the proposer's digest (finding mode). The captain's
    format (roles/CAPTAIN.md): at most 10, each {pkt, mode, finding <= 200 chars, req_ids, champion}, every
    req_id from a TRAIN bundle. A hint for another champion, a non-TRAIN req_id or a bad row is dropped."""
    def hint(self, **kw):
        h = {"pkt": "P-1", "mode": "PROC_KNOWLEDGE_GAP", "finding": "carriers walk when detention terms are missing",
             "req_ids": ["train-1134f6cf:frt-tr-17:0:1134f6cf20a5"], "champion": "v0"}
        h.update(kw)
        return h

    def write(self, rows):
        import json
        import tempfile
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        f.write(rows if isinstance(rows, str) else json.dumps(rows))
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_load_hints_filters_and_caps(self):
        from coach.loop import compose
        good = self.hint()
        rows = [good, self.hint(champion="card-x"), self.hint(req_ids=["select-1:frt-va-05"]),
                self.hint(finding="x" * 201), self.hint(req_ids=[]), {"mode": "M"}] + [self.hint(pkt=f"P-{i}")
                                                                                       for i in range(2, 14)]
        got = compose.load_hints(self.write(rows), {"v0"})
        self.assertEqual(got[0], good)
        self.assertEqual(len(got), compose.MAX_HINTS)
        self.assertTrue(all(h["champion"] == "v0" and h["req_ids"] for h in got))

    def test_missing_or_bad_file_gives_no_hints(self):
        from coach.loop import compose
        self.assertEqual(compose.load_hints(os.path.join(ROOT, "no-such-hints.json"), {"v0"}), [])
        self.assertEqual(compose.load_hints(self.write("{not json"), {"v0"}), [])
        self.assertEqual(compose.load_hints(self.write({"a": 1}), {"v0"}), [])

    def test_hints_reach_the_proposer_digest(self):
        from tests.loop.test_wiring import Composer as CT
        t = CT()
        t.setUp()
        comp, _, _ = t.make(0.5)
        champ = t.champ()
        path = self.write([self.hint(champion=champ["id"])])
        with mock.patch.dict(os.environ, {"COACH_HINTS": path}):
            comp(champ, {"round": 1, "keeps": 0, "skip_modes": []})
        self.assertEqual(t.digest["hints"], [self.hint(champion=champ["id"])])

    def test_no_hints_file_leaves_the_digest_unchanged(self):
        from tests.loop.test_wiring import Composer as CT
        t = CT()
        t.setUp()
        comp, _, _ = t.make(0.5)
        with mock.patch.dict(os.environ, {"COACH_HINTS": os.path.join(ROOT, "no-such-hints.json")}):
            comp(t.champ(), {"round": 1, "keeps": 0, "skip_modes": []})
        self.assertNotIn("hints", t.digest)


class TierCPlanText(unittest.TestCase):
    def test_plan_names_the_missing_veto(self):
        text = planner.format_plan(planner.plan(0.5))
        self.assertNotIn("each KEEP gets", text)
        self.assertIn("never auto-promoted", text)


if __name__ == "__main__":
    unittest.main()
