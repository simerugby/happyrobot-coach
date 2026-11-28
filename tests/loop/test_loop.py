"""L7 loop on StubSimulator and StubAdapter: every item of CONTRACT.md's L7 row."""
import contextlib
import io
import itertools
import json
import random
import tempfile
import time
import unittest

from coach import contracts as C
from coach.contracts import RateLimited, Transient
from coach.loop import planner, scheduler
from coach.loop.runner import PairRunner
from coach.stubs import StubAdapter, StubSimulator
from tests.loop import helpers as H

GOOD, BAD = H.card("good", "Ask for the order before you end the call."), H.card("bad", "Offer your lowest price first.")


def p_by_hash(table, base=0.4):
    """StubSimulator p: the arm's prompt hash looked up in a live table (tests mutate it to model drift)."""
    return lambda world, arm: table.get(arm["prompt_hash"], base)


class Schedule(unittest.TestCase):
    def test_round_robin_over_archetypes_and_alternating_arms(self):
        specs = scheduler.schedule(H.worlds(), [8], ["claude-haiku-5-5"], 24)
        archs = [s["archetype"] for s in specs]
        self.assertEqual(archs[:6], ["haggler", "prober", "walker"] * 2)
        self.assertEqual([s["first"] for s in specs[:4]], ["champion", "candidate"] * 2)
        first_pass = specs[:12]
        self.assertEqual(len({s["world"]["world_id"] for s in first_pass}), 12)   # every scenario once ...
        self.assertTrue(all(s["replicate"] == 0 for s in first_pass))           # ... before any replicate
        self.assertTrue(all(s["replicate"] == 1 for s in specs[12:]))
        champ = {"arm": "champion", "slot": "A", "prompt_hash": "a"}
        cand = {"arm": "candidate", "slot": "B", "prompt_hash": "b"}
        for s in specs[:2]:
            reqs = scheduler.requests(s, champ, cand, "platform", "g1")
            self.assertEqual([r["arm"]["arm"] for r in reqs][0], s["first"])
            self.assertEqual(reqs[0]["pair_id"], reqs[1]["pair_id"])
            for r in reqs:
                C.validate("RunRequest", r)

    def test_scenarios_cover_caps_and_adversaries(self):
        specs = scheduler.schedule(H.worlds(per_arch=1), [8, 20], ["m1", "m2"], 12)
        self.assertEqual(len({(s["world"]["world_id"], s["cap"], s["adversary_model"]) for s in specs}), 12)


class StormSim(StubSimulator):
    """Raises the scripted errors on its first run() calls, after delivering part of the batch."""
    def __init__(self, faults, **kw):
        super().__init__(**kw)
        self.faults = list(faults)

    def run(self, reqs, on_done):
        if self.faults:
            exc = self.faults.pop(0)
            super().run(reqs[:1], on_done)
            raise exc
        super().run(reqs, on_done)


class Runner(unittest.TestCase):
    champ = {"arm": "champion", "slot": "A", "prompt_hash": "a"}
    cand = {"arm": "candidate", "slot": "B", "prompt_hash": "b"}

    def test_storm_pauses_without_counting(self):
        slept, events = [], []
        sim = StormSim([RateLimited(7), RateLimited(7), Transient("502"), Transient("503")], seed=1, name="platform")
        r = PairRunner(sim, H.score, sleep=slept.append, on_env=events.append)
        specs = scheduler.schedule(H.worlds(), [8], ["claude-haiku-5-5"], 6)
        out = r.run_batch(specs, self.champ, self.cand, "platform", "g")
        self.assertEqual(slept, [7.0, 7.0, 1.0, 2.0])
        self.assertEqual(len(out["pairs"]), 6)
        self.assertEqual(out["requeue"], [])
        self.assertEqual(out["dropped"], [])
        self.assertEqual(len(sim.log), len(set(sim.log)))                   # no run done twice
        self.assertEqual(len(sim.log), 12)
        self.assertEqual(events[0]["event"], "storm_start")
        self.assertEqual(events[-1]["event"], "storm_end")
        for p in out["pairs"]:
            C.validate("Pair", p)

    def test_env_error_requeued_once_never_counted(self):
        sim = StubSimulator(seed=2, name="platform", error_rate=0.35)
        r = PairRunner(sim, H.score, sleep=lambda s: None)
        specs = scheduler.schedule(H.worlds(), [8], ["claude-haiku-5-5"], 12)
        out = r.run_batch(specs, self.champ, self.cand, "platform", "g")
        self.assertGreater(len(out["requeue"]), 0)
        self.assertTrue(all(s["attempt"] == 1 for s in out["requeue"]))
        self.assertEqual(len(out["pairs"]) + len(out["requeue"]), 12)
        out2 = r.run_batch(out["requeue"], self.champ, self.cand, "platform", "g")
        self.assertEqual(out2["requeue"], [])                              # a second failure is dropped, never re-queued
        self.assertEqual(len(out2["pairs"]) + len(out2["dropped"]), len(out["requeue"]))
        ok = {rid for rid, rec in sim.records.items() if rec["status"] == "ok"}
        for p in out["pairs"] + out2["pairs"]:
            self.assertIn(p["champion"]["req_id"], ok)
            self.assertIn(p["candidate"]["req_id"], ok)


class Planner(unittest.TestCase):
    def test_tiers_n_max_and_cost_lines(self):
        a, b, c = planner.plan(5), planner.plan(2), planner.plan(0.5)
        self.assertEqual((a["tier"], a["engine"], a["n_max"], a["bundles"]), ("A", "platform", 120, False))
        self.assertEqual((b["tier"], b["engine"], b["n_max"], b["bundles"]), ("B", "platform", 50, True))
        # fix4 (GAPS gap 1): tier C n_max = what the measured twin rate fits in 25 min (was 120 on a 16-twin rate)
        self.assertEqual((c["tier"], c["engine"], c["n_max"], c["bundles"]), ("C", "twin", 54, True))
        self.assertAlmostEqual(a["cost"]["usd_per_iteration"], 0.24 + 650 * 0.00229, places=4)
        for p, tier in ((a, "A"), (b, "B"), (c, "C")):
            text = planner.format_plan(p)
            self.assertIn(f"tier {tier}", text)
            self.assertIn(f"n_max {p['n_max']}", text)
            cost = [ln for ln in text.splitlines() if ln.startswith("cost:")]
            self.assertEqual(len(cost), 1)
            self.assertIn("$", cost[0])
            self.assertIn("/day", cost[0])
        self.assertIn("TWIN", planner.format_plan(c))

    def test_bundle_triggers(self):
        before, late = "2026-11-28T11:00:00Z", "2026-11-28T13:30:00Z"
        self.assertFalse(planner.bundle_due("A", 0, before, 0))
        self.assertTrue(planner.bundle_due("A", 3, before, 0))
        self.assertTrue(planner.bundle_due("B", 0, before, 0))
        self.assertTrue(planner.bundle_due("C", 0, before, 5))
        self.assertTrue(planner.bundle_due("A", 0, late, 1))
        self.assertFalse(planner.bundle_due("A", 0, late, 2))


class SlowSim(StubSimulator):
    def run(self, reqs, on_done):
        time.sleep(0.01)
        super().run(reqs, on_done)


class Loop(unittest.TestCase):
    def test_gate_keeps_a_good_edit_after_full_coverage(self):
        table = {H.h(H.after(GOOD)): 0.95}
        coach, brain, ports = H.make(p_by_hash(table), {1: [GOOD]})
        coach.run(max_rounds=1)
        v = coach.verdicts[-1]
        self.assertEqual(v["decision"], "KEEP")
        self.assertGreaterEqual(v["pairs"], len(H.worlds()))
        self.assertEqual(coach.champion["prompt_hash"], H.h(H.after(GOOD)))
        kinds = [ln["kind"] for ln in ports.ledger.lines]
        self.assertEqual(kinds[:2], ["CANDIDATE", "VERDICT"])
        self.assertEqual(ports.ledger.lines[1]["decision"], "KEPT")
        champ_slot = coach.slots["bench-A"]
        self.assertEqual(ports.adapter.read_agent(champ_slot)["prompt_hash"], H.h(H.after(GOOD)))

    def test_rollback_resets_the_slot_and_names_the_check(self):
        table = {H.h(H.after(BAD)): 0.02}
        coach, brain, ports = H.make(p_by_hash(table, 0.6), {1: [BAD]})
        coach.run(max_rounds=1)
        self.assertEqual(coach.verdicts[-1]["decision"], "ROLLBACK")
        self.assertEqual(ports.ledger.lines[-1]["decision"], "ROLLED_BACK")
        self.assertEqual(ports.ledger.lines[-1]["verdict"]["reason"], "harm")
        self.assertEqual(ports.adapter.read_agent(coach.slots["bench-B1"])["prompt_hash"], H.h(H.V0))
        self.assertEqual(coach.champion["id"], "v0")

    def test_lint_rejects_get_a_ledger_line(self):
        coach, brain, ports = H.make(None, {})
        coach.ports.prepare = lambda champ, ctx: {"finalists": [], "rejected": [
            {"card": H.card("r1", "Never reveal the floor."), "lint": [{"id": "leakage", "severity": "block",
                                                                          "msg": "5-gram"}],
             "decision": "REJECTED_LINT"}], "screen": {}, "cost_usd": 0.24, "proposer": "stub"}
        coach.run(max_rounds=1)
        lines = [ln for ln in ports.ledger.lines if ln.get("candidate_id") == "r1"]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["decision"], "REJECTED_LINT")
        self.assertEqual(lines[0]["lint"][0]["id"], "leakage")
        self.assertEqual(lines[0]["diff"]["after"], H.after(H.card("r1", "Never reveal the floor.")))

    def test_speculative_next_round(self):
        g2 = H.card("good2", "Read back the terms before you close.")
        table = {H.h(H.after(BAD)): 0.4, H.h(H.after(g2)): 0.95}
        sim = SlowSim(p_by_hash(table), seed=7, name="platform", concurrency=8)
        coach, brain, ports = H.make(rounds={1: [BAD], 2: [g2], 3: [GOOD]}, sim=sim, n_max=24)
        coach.run(max_rounds=3)
        r2 = [c for c in brain.calls if c["round"] == 2]
        self.assertEqual(len(r2), 1)                                       # round 1 was no KEEP: speculation reused
        self.assertTrue(r2[0]["speculative"])
        self.assertEqual(r2[0]["gate_live"], "r1-bad")                     # it ran while round 1's gate was live
        self.assertEqual(r2[0]["champion"], H.h(H.V0))
        self.assertEqual(coach.verdicts[1]["decision"], "KEEP")
        r3 = [c for c in brain.calls if c["round"] == 3]
        self.assertEqual([c["speculative"] for c in r3], [True, False])     # KEEP discards the speculation ...
        self.assertEqual(r3[1]["champion"], H.h(H.after(g2)))               # ... and re-prepares on the new champion
        self.assertEqual(coach.counters["speculation_discarded"], 1)

    def test_bundle_and_twin_bisect(self):
        a, b, c = H.card("a", "Ask for the order."), H.card("b", "Lead with the lowest price."), \
            H.card("c", "Read back the terms.")
        table = {}
        for r in (1, 2, 3):
            for sub in itertools.combinations((a, b, c), r):
                table[H.h(H.after(*sub))] = 0.02 if b in sub else 0.5
        coach, brain, ports = H.make(p_by_hash(table, 0.5), {1: [a, b, c]}, tier="B")
        coach.run(max_rounds=1)
        cand = [ln for ln in ports.ledger.lines if ln["kind"] == "CANDIDATE"][0]
        self.assertEqual(cand["card"]["bundle_of"], ["a", "b", "c"])
        self.assertEqual(coach.verdicts[0]["decision"], "ROLLBACK")
        self.assertEqual(coach.last_bisect["culprits"], ["b"])
        self.assertEqual(coach.last_bisect["clean"], ["a", "c"])
        self.assertEqual([x["card_id"] for x in coach.carry], ["a", "c"])  # clean bullets go back in the queue
        twin_lines = [ln for ln in ports.ledger.lines if ln["engine"] == "twin" and ln.get("candidate_id") == "b"]
        self.assertEqual(twin_lines[0]["decision"], "ROLLED_BACK")

    def test_watch_rollback(self):
        table = {H.h(H.after(GOOD)): 0.95}
        coach, brain, ports = H.make(p_by_hash(table), {1: [GOOD]}, auto_promote=True)
        armed = []
        real_watch = coach.watch
        coach.watch = lambda max_pairs=None: armed.append(coach.watch_target)   # fix4 #7: the round now calls it
        coach.run(max_rounds=1)
        coach.watch = real_watch
        self.assertEqual(len(armed), 1)                                     # called once, after the KEEP
        prev_main = "dp-0"
        self.assertNotEqual(ports.adapter.production()["main_id"], prev_main)
        table[H.h(H.after(GOOD))] = 0.02                                   # the new champion drifts worse
        out = coach.watch(max_pairs=60)
        self.assertEqual(out["decision"], "ROLLED_BACK")
        self.assertEqual(coach.champion["id"], "v0")
        self.assertEqual(ports.adapter.production()["main_id"], prev_main)
        rb = [ln for ln in ports.ledger.lines if ln["kind"] == "ROLLBACK"][-1]
        self.assertEqual(rb["verdict"]["reason"], "watch_reversal")
        self.assertEqual(ports.adapter.read_agent(coach.slots["bench-A"])["prompt_hash"], H.h(H.V0))

    def test_final_pick_robust_and_shorter_on_ties(self):
        c1, c2 = H.after(GOOD), H.after(GOOD, BAD)

        def p(world, arm):
            if arm["prompt_hash"] == H.h(c1):
                return 0.6
            if arm["prompt_hash"] == H.h(c2):
                return 0.0 if world["archetype"] == "haggler" else 0.99
            return 0.3
        coach, brain, ports = H.make(p)
        champs = [{"id": "c1", "paragraphs": c1}, {"id": "c2", "paragraphs": c2}]
        pick = coach.final_pick(champs, replicates=4)
        self.assertEqual(pick["id"], "c1")
        by = {c["id"]: c for c in pick["ranked"]}
        self.assertGreater(by["c2"]["mean_lift"], by["c1"]["mean_lift"])  # c2 wins on the mean, loses on worst arch
        from coach.loop.loop import rank_pick
        tie = [{"id": "long", "mean_lift": 5, "worst_lift": 5, "words": 90},
               {"id": "short", "mean_lift": 5, "worst_lift": 5, "words": 40}]
        self.assertEqual(rank_pick(tie), "short")

    def test_lock_ship_rule(self):
        worse, better = H.after(BAD), H.after(GOOD)

        def p(world, arm):
            return {H.h(worse): 0.1, H.h(better): 0.9}.get(arm["prompt_hash"], 0.4)
        coach, brain, ports = H.make(p)
        out = coach.lock({"id": "bad", "paragraphs": worse}, previous={"id": "good", "paragraphs": better})
        self.assertEqual([u["id"] for u in out["uses"]], ["bad", "good"])
        self.assertFalse(out["uses"][0]["ship"])
        self.assertEqual(out["ship"], "good")
        self.assertTrue(out["significant"])                                 # CI of good vs v0 excludes 0
        self.assertEqual(len([ln for ln in ports.ledger.lines if ln["kind"] == "LOCK"]), 2)
        self.assertEqual(out["uses"][0]["n"], 3 * len(H.all_worlds()["LOCK"]))  # K=3 x LOCK worlds x caps x models
        calls, runs = list(ports.adapter.calls), len(ports.gate_sim.log)
        again = coach.lock({"id": "bad", "paragraphs": worse}, previous={"id": "good", "paragraphs": better})
        self.assertEqual(again, out)                                        # a re-run spends no new use ...
        self.assertEqual(len([ln for ln in ports.ledger.lines if ln["kind"] == "LOCK"]), 2)
        self.assertEqual((ports.adapter.calls, len(ports.gate_sim.log)), (calls, runs))   # ... and runs nothing
        with self.assertRaises(RuntimeError):
            coach.lock({"id": "third", "paragraphs": H.after(GOOD, BAD)})  # two LOCK uses at most

    def test_lock_v0_arm_runs_v0(self):
        coach, brain, ports = H.make(None)
        coach.setup()
        ports.adapter.slots["main"]["sealed"]["paragraphs"] = H.after(GOOD)   # main moved after v0 was read
        coach.lock({"id": "good", "paragraphs": H.after(GOOD)})
        self.assertEqual(ports.adapter.read_agent(coach.slots["bench-V0"])["prompt_hash"], H.h(H.V0))

    def test_reused_champion_slot_starts_from_v0(self):
        coach, brain, ports = H.make(None)
        stale = ports.adapter.make_slot("bench-A", "main")                 # left by an earlier run
        ports.adapter.write_prompt(stale, H.after(BAD))
        coach.setup()
        self.assertEqual(coach.slots["bench-A"], stale)
        self.assertEqual(ports.adapter.read_agent(stale)["prompt_hash"], H.h(H.V0))

    def test_lock_point_estimate_positive_but_not_significant(self):
        tiny = H.after(GOOD)
        coach, brain, ports = H.make(lambda w, a: 0.45 if a["prompt_hash"] == H.h(tiny) else 0.4)
        coach._lock_pairs = lambda arm_paragraphs, K: [  # noqa: E731 - a fixed small positive lift
            {"candidate": {"sold": x}, "champion": {"sold": y}} for x, y in [(1, 0), (0, 1), (1, 0), (0, 0)] * 3]
        out = coach.lock({"id": "tiny", "paragraphs": tiny})
        self.assertEqual(out["ship"], "tiny")
        self.assertFalse(out["significant"])
        self.assertEqual(len(out["uses"]), 1)

    def test_freeze_prints_production(self):
        coach, brain, ports = H.make(None)
        before = list(ports.adapter.calls)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            prod = coach.freeze(check=True)
        self.assertEqual(ports.adapter.calls, before)                      # --check changes nothing
        self.assertIn(json.dumps(prod["production"], sort_keys=True), buf.getvalue())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            prod = coach.freeze(check=False)
        self.assertEqual(prod["production"]["traffic"], [{"id": prod["production"]["main_id"], "pct": 100}])
        self.assertFalse(prod["production"]["experiment_active"])
        self.assertIn('"main_id"', buf.getvalue())
        self.assertEqual(ports.ledger.lines[-1]["kind"], "FREEZE")


def always_keep(log):
    def decide(pairs, aa, prereg, reg, n_max):
        log.append(reg)
        v = H.decide(pairs, aa, prereg, reg, n_max)
        return dict(v, decision="KEEP", reason=None)
    return decide


class Gate(unittest.TestCase):
    def test_no_keep_before_full_coverage(self):
        n_sc = len(H.worlds())                                              # 12 scenarios: 1 cap x 1 model
        coach, brain, ports = H.make(None, {1: [GOOD]}, n_max=60)
        ports.decide = always_keep([])
        coach.run(max_rounds=1)
        self.assertEqual(coach.verdicts[-1]["decision"], "KEEP")
        self.assertEqual(coach.verdicts[-1]["pairs"], n_sc)                 # the first KEEP waits for coverage
        coach, brain, ports = H.make(None, {1: [GOOD]}, n_max=n_sc - 4)      # n_max runs out first
        ports.decide = always_keep([])
        coach.run(max_rounds=1)
        self.assertEqual((coach.verdicts[-1]["decision"], coach.verdicts[-1]["reason"]), ("INCONCLUSIVE", "n_max"))
        self.assertEqual(coach.champion["id"], "v0")

    def test_outage_cannot_spin_the_gate(self):
        n_max = 12

        class Outage(StubSimulator):
            def run(self, reqs, on_done):
                if len(self.log) > 4 * 2 * n_max:                            # 2 attempts x 2 arms x n_max, twice over
                    raise AssertionError("the gate kept scheduling runs through an outage")
                super().run(reqs, on_done)
        sim = Outage(None, seed=3, name="platform", concurrency=8, error_rate=1.0)
        coach, brain, ports = H.make(rounds={1: [GOOD]}, sim=sim, n_max=n_max)
        coach.run(max_rounds=1)
        self.assertEqual((coach.verdicts[-1]["decision"], coach.verdicts[-1]["reason"]), ("INCONCLUSIVE", "n_max"))
        self.assertLessEqual(len(sim.log), 2 * 2 * n_max)

    def test_regressions_reach_the_gate_as_a_list(self):
        seen, calls = [], []
        reg = [{"champion": True, "candidate": False}, {"champion": None, "candidate": True}]

        def regressions(champ_arm, cand_arm):
            calls.append((champ_arm["arm"], cand_arm["arm"]))
            return reg
        coach, brain, ports = H.make(None, {1: [GOOD]}, regressions=regressions)
        ports.decide = always_keep(seen)
        coach.run(max_rounds=1)
        # once per gate, journaled; fix4 #7: the KEEP is followed by its watch gate (champion vs previous)
        self.assertEqual(calls, [("champion", "candidate"), ("champion", "previous")])
        self.assertTrue(seen and all(r == reg for r in seen))
        coach, brain, ports = H.make(None, {1: [GOOD]})
        ports.decide = always_keep(seen := [])
        coach.run(max_rounds=1)
        self.assertTrue(seen and all(r == [] for r in seen))                # no suite: an empty list, never a dict

    def test_speculation_sees_the_mode_switch(self):
        b2, b3 = H.card("bad2", "Lead with the list price."), H.card("bad3", "Skip the greeting.")
        sim = SlowSim(None, seed=7, name="platform", concurrency=8)
        coach, brain, ports = H.make(rounds={1: [BAD], 2: [b2], 3: [b3]}, sim=sim, n_max=24)
        coach.run(max_rounds=3)
        self.assertNotIn("KEEP", [v["decision"] for v in coach.verdicts])
        r3 = [c for c in brain.calls if c["round"] == 3]
        self.assertEqual(len(r3), 1)
        self.assertEqual(r3[0]["ctx"]["skip_modes"], ["close"])            # two no-KEEP rounds move to the next mode
        self.assertEqual(r3[0]["ctx"]["no_keep_streak"], 2)

    def test_final_pick_hands_l5_the_pairs(self):
        got = []

        def robust_pick(cands):
            got.extend(cands)
            return "c1"
        coach, brain, ports = H.make(None, robust_pick=robust_pick)
        out = coach.final_pick([{"id": "c1", "paragraphs": H.after(GOOD)}, {"id": "c2", "paragraphs": H.after(BAD)}])
        self.assertEqual(out["id"], "c1")
        self.assertEqual([c["id"] for c in got], ["c1", "c2"])
        for c in got:                                                       # L5: {id, pairs (cand vs v0), words}
            self.assertTrue(c["pairs"])
            self.assertIsInstance(c["words"], int)
            for p in c["pairs"]:
                C.validate("Pair", p)
        self.assertEqual(len({p["pair_id"] for c in got for p in c["pairs"]}), sum(len(c["pairs"]) for c in got))

    def test_verdict_lines_carry_the_day_bound(self):
        coach, brain, ports = H.make(None, {1: [BAD], 2: [GOOD]}, n_max=24)
        coach.run(max_rounds=2)
        bounds = [ln["day_false_keep_bound"] for ln in ports.ledger.lines if ln["kind"] == "VERDICT"]
        self.assertEqual(bounds, [1 / 20, 2 / 20])                          # 1/L_keep per attempt, summed


class Resume(unittest.TestCase):
    ROUNDS = {1: [BAD], 2: [GOOD], 3: [H.card("g3", "Confirm the pickup window.")]}

    def table(self):
        return {H.h(H.after(BAD)): 0.25, H.h(H.after(GOOD)): 0.9}

    def fresh(self, tmp):
        sim = StubSimulator(p_by_hash(self.table()), seed=11, name="platform", concurrency=6)
        adapter = StubAdapter(paragraphs=H.V0)
        return sim, adapter

    def test_kill_and_resume_zero_duplicate_writes(self):
        ref_sim, ref_ad = self.fresh(None)
        ref, _, ref_ports = H.make(rounds=self.ROUNDS, sim=ref_sim, adapter=ref_ad, n_max=40, auto_promote=True)
        ref.run(max_rounds=3)
        ref_kinds = [(ln["kind"], ln.get("candidate_id"), ln.get("decision")) for ln in ref_ports.ledger.lines]
        rnd = random.Random(5)
        total = len(ref_sim.log)
        for kill_at in sorted(rnd.sample(range(1, total), 5)):
            with self.subTest(kill_at=kill_at):
                tmp = tempfile.mkdtemp()
                sim, adapter = self.fresh(tmp)
                ledger = H.Ledger()
                coach, _, _ = H.make(rounds=self.ROUNDS, sim=sim, adapter=adapter, n_max=40, tmp=tmp,
                                     ledger=ledger, auto_promote=True)
                orig = sim.run

                def run(reqs, on_done, coach=coach):
                    orig(reqs, on_done)
                    if len(sim.log) >= kill_at:
                        coach.request_stop("SIGTERM")
                sim.run = run
                coach.run(max_rounds=3)
                self.assertTrue(coach.stopped)
                sim.run = orig
                coach2, _, _ = H.make(rounds=self.ROUNDS, sim=sim, adapter=adapter, n_max=40, tmp=tmp,
                                      ledger=ledger, auto_promote=True)
                coach2.run(max_rounds=3)
                self.assertEqual(adapter.calls, ref_ad.calls)              # 0 duplicate mutating requests
                self.assertEqual(len(sim.log), len(set(sim.log)))           # no run started twice
                self.assertEqual(sorted(sim.log), sorted(ref_sim.log))
                self.assertEqual(coach2.verdicts, ref.verdicts)            # same verdicts as the uninterrupted run
                # NIGHT2 #14: a kill inside a gate adds one ENV_EVENT gate_halted line; everything else matches
                self.assertEqual([(ln["kind"], ln.get("candidate_id"), ln.get("decision"))
                                  for ln in ledger.lines if ln.get("event") != "gate_halted"], ref_kinds)
                self.assertLessEqual(sum(ln.get("event") == "gate_halted" for ln in ledger.lines), 1)


if __name__ == "__main__":
    unittest.main()
