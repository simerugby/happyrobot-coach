"""READINESS risk 3, B09, B11, B12 and D13 loop items: the loop never quits on an empty queue and names its
stop, every conversation leaves runs/transcripts/<req_id>.json, resume_bench (B12), the $60 day cap
(DECISIONS M1), promotion off by default with --stage for the on-stage round, and init's v0 check."""
import argparse
import collections
import contextlib
import datetime as dt
import io
import json
import math
import os
import tempfile
import unittest
from unittest import mock

from coach import contracts as C
from coach.loop import planner, resume_bench, scheduler, transcripts
from coach.stubs import StubAdapter, StubSimulator
from tests.loop import helpers as H
from tests.loop.test_cli import cli

GOOD, BAD = H.card("good", "Ask for the order before you end the call."), H.card("bad", "Offer your lowest price first.")


def p_by_hash(table, base=0.4):
    return lambda world, arm: table.get(arm["prompt_hash"], base)


def ticking(start, step_min=1.0):
    """A clock that moves step_min minutes on every read."""
    n = [0]

    def clock():
        t = start + dt.timedelta(minutes=step_min * n[0])
        n[0] += 1
        return t
    return clock


class EmptyQueue(unittest.TestCase):
    def test_an_empty_round_is_retried_and_never_ends_the_run_alone(self):
        t0 = dt.datetime(2026, 11, 28, 10, 0)
        table = {H.h(H.after(GOOD)): 0.95}
        coach, brain, ports = H.make(p_by_hash(table), {2: [GOOD]}, clock=ticking(t0))
        res = coach.run(until=t0 + dt.timedelta(minutes=2.5))       # rounds read 10:00, 10:01, 10:02; 10:03 is past
        self.assertEqual(res["rounds"], 3)
        self.assertEqual((res["stopped"], res["stop_reason"]), (False, "time_box"))
        self.assertEqual([v["decision"] for v in coach.verdicts], ["KEEP"])   # round 2, the empty round's retry
        none = [ln for ln in ports.ledger.lines if ln.get("decision") == "NO_FINALIST"]
        self.assertEqual([ln["candidate_id"] for ln in none], ["r1-none", "r3-none"])   # never two in a row
        fresh = [c for c in brain.calls if not c["speculative"]]
        self.assertEqual([c["ctx"].get("train_epoch") for c in fresh], [None, 1, 1])   # TRAIN re-read after r1

    def test_an_empty_round_moves_to_the_next_mode_then_cycles(self):
        coach, brain, ports = H.make(None)
        seen = []

        def prepare(champion, ctx):
            seen.append(dict(ctx))
            modes = {1: ["PRICE", "CLOSE"], 2: []}.get(ctx["round"], ["CLOSE"])
            return {"finalists": [], "rejected": [], "screen": {}, "cost_usd": 0.0, "proposer": "stub",
                    "train": {"modes": modes}}
        ports.prepare = prepare
        res = coach.run(max_rounds=5)
        self.assertEqual((res["rounds"], res["stop_reason"]), (2, "no_finalist"))   # #37: 2 empty rounds in a row
        self.assertEqual([c["skip_modes"] for c in seen], [[], ["PRICE"]])       # top mode skipped
        again, _, ports2 = H.make(None, tmp=coach.journal.path.rsplit("journal", 1)[0])
        ports2.prepare = prepare
        res = again.run(max_rounds=3)                                        # the operator's restart retries
        self.assertEqual(res["stop_reason"], "max_rounds")
        self.assertEqual([c["skip_modes"] for c in seen], [[], ["PRICE"], []])   # none left at r2: all back
        self.assertEqual([c.get("train_epoch") for c in seen], [None, 1, 2])

    def test_resume_after_empty_rounds_replays_the_same_state(self):
        tmp = tempfile.mkdtemp()
        sim, adapter = StubSimulator(p_by_hash({H.h(H.after(GOOD)): 0.95}), seed=7, name="platform"), \
            StubAdapter(paragraphs=H.V0)
        coach, brain, _ = H.make(rounds={2: [GOOD]}, sim=sim, adapter=adapter, tmp=tmp)
        coach.run(max_rounds=3)
        again, brain2, _ = H.make(rounds={2: [GOOD]}, sim=sim, adapter=adapter, tmp=tmp)
        res = again.replay()
        self.assertEqual(res["rounds"], 3)
        self.assertEqual((again.train_epoch, again.verdicts), (coach.train_epoch, coach.verdicts))
        self.assertFalse(brain2.calls)                                    # every prepare came from the journal


class StopReasons(unittest.TestCase):
    def test_run_needs_a_time_box_or_a_round_cap(self):
        coach, _, _ = H.make(None)
        with self.assertRaises(ValueError):
            coach.run()

    def test_a_requested_stop_names_its_signal(self):
        coach, _, ports = H.make(None, {1: [GOOD]})
        orig = ports.gate_sim.run

        def run(reqs, on_done):
            orig(reqs, on_done)
            coach.request_stop("SIGTERM")
        ports.gate_sim.run = run
        res = coach.run(max_rounds=5)
        self.assertEqual((res["stopped"], res["stop_reason"]), (True, "SIGTERM"))

    def test_budget_cap_stops_before_the_round_that_would_pass_it(self):
        coach, brain, _ = H.make(None, budget_usd=0.3, iter_usd=0.24)    # each prepare spends 0.24
        res = coach.run(max_rounds=10)
        self.assertEqual((res["rounds"], res["stop_reason"]), (1, "budget"))   # before #37's 2-empty-round stop
        self.assertAlmostEqual(res["spent_usd"], 0.24)
        self.assertLessEqual(res["spent_usd"], 0.3)

    def test_decision_cap_holds_across_a_resume(self):
        tmp = tempfile.mkdtemp()
        sim, adapter = StubSimulator(None, seed=7, name="platform"), StubAdapter(paragraphs=H.V0)
        coach, _, _ = H.make(rounds={1: [BAD], 2: [GOOD]}, sim=sim, adapter=adapter, tmp=tmp, max_decisions=1)
        res = coach.run(max_rounds=5)
        self.assertEqual((len(coach.verdicts), res["stop_reason"]), (1, "decision_cap"))
        runs = len(sim.log)
        again, _, _ = H.make(rounds={1: [BAD], 2: [GOOD]}, sim=sim, adapter=adapter, tmp=tmp, max_decisions=1)
        res = again.run(max_rounds=5)
        self.assertEqual((len(again.verdicts), res["stop_reason"], len(sim.log)), (1, "decision_cap", runs))


class DayCap(unittest.TestCase):
    def test_planned_day_cost_stays_under_the_cap(self):
        for tau in (0.2, 0.5, 2, 5, 50, 5000):
            with self.subTest(tau=tau):
                p = planner.plan(tau)
                usd = p["cost"]["usd_per_iteration"]
                self.assertEqual(p["decision_cap"], math.floor(60.0 / usd))
                self.assertEqual(p["decisions"], min(p["decisions_fit"], p["decision_cap"]))
                self.assertLessEqual(p["cost"]["usd_per_day"], 60.0)
                line = [ln for ln in planner.format_plan(p).splitlines() if ln.startswith("day cap:")]
                self.assertEqual(len(line), 1)
                self.assertIn("$60.00", line[0])
                self.assertIn(f"at most {p['decision_cap']} decisions", line[0])

    def test_readiness_tier_c_plan_is_capped(self):
        p = planner.plan(0.5)                       # READINESS B11: $2.05/iteration, $118.85/day uncapped
        # fix4 (GAPS gap 1): tier C n_max 54 at the measured 6-process twin rate (2.18 pairs/min), so 9 fit in the day
        self.assertEqual(p["pairs_per_decision"], 54)
        self.assertEqual((p["decisions_fit"], p["decision_cap"], p["decisions"]), (9, 30, 9))
        self.assertLessEqual(p["cost"]["usd_per_day"], 60.0)


class Transcripts(unittest.TestCase):
    def test_every_record_lands_under_its_encoded_req_id(self):
        d = tempfile.mkdtemp()
        store = transcripts.Store(d)
        sim = transcripts.Recording(StubSimulator(seed=1, name="platform"), store)
        self.assertEqual((sim.name, sim.capacity()["concurrency"]), ("platform", 4))    # the wrapped sim's own
        specs = scheduler.schedule(H.worlds(), [8], ["claude-haiku-5-5"], 3)
        reqs = [r for s in specs for r in scheduler.requests(s, {"arm": "champion", "slot": "A", "prompt_hash": "a"},
                                                             {"arm": "candidate", "slot": "B", "prompt_hash": "b"},
                                                             "platform", "r1-card")]
        got = []
        sim.run(reqs, got.append)
        self.assertEqual(len(got), 6)
        self.assertEqual(sorted(os.listdir(d)), sorted(transcripts.filename(r["req_id"]) for r in reqs))
        self.assertTrue(all(":" not in f for f in os.listdir(d)))
        for rec in got:
            self.assertEqual(transcripts.read(d, rec["req_id"]), rec)
            C.validate("RunRecord", transcripts.read(d, rec["req_id"]))
        out = sim.replay(got[0], 2, {"arm": "candidate", "slot": "B", "prompt_hash": "b"}, 2)
        for rec in out:
            self.assertEqual(transcripts.read(d, rec["req_id"]), rec)
        self.assertEqual(store.written, 8)

    def test_names_are_distinct_and_windows_safe(self):
        ids = ["a:b", "a%3Ab", "a/b", "a\\b", "x?*<>|\"", "train-ab:se-x-0:0:ff"]
        names = [transcripts.filename(i) for i in ids]
        self.assertEqual(len(set(names)), len(ids))
        for n in names:
            self.assertFalse(set(n) & set(':/\\?*<>|"'), n)

    def test_a_loop_run_writes_one_transcript_per_conversation(self):
        d = tempfile.mkdtemp()
        sim = transcripts.Recording(StubSimulator(p_by_hash({H.h(H.after(GOOD)): 0.95}), seed=7, name="platform",
                                                  concurrency=8), transcripts.Store(d))
        coach, _, _ = H.make(rounds={1: [GOOD]}, sim=sim)
        coach.run(max_rounds=1)
        self.assertGreater(len(sim.log), 0)
        self.assertEqual(sorted(os.listdir(d)), sorted(transcripts.filename(r) for r in set(sim.log)))

    def test_a_failed_write_is_counted_never_raised(self):
        blocker = os.path.join(tempfile.mkdtemp(), "file")
        with open(blocker, "w") as f:
            f.write("x")
        store = transcripts.Store(os.path.join(blocker, "transcripts"))   # a file where the folder should be
        got = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            transcripts.Recording(StubSimulator(seed=1, name="platform"), store).run(
                [dict(scheduler.requests(scheduler.schedule(H.worlds(), [8], ["m"], 1)[0],
                                         {"arm": "champion", "slot": "A", "prompt_hash": "a"},
                                         {"arm": "candidate", "slot": "B", "prompt_hash": "b"}, "platform", "g")[0])],
                got.append)
        self.assertEqual((len(got), store.errors, store.written), (1, 1, 0))
        self.assertIn("not written", err.getvalue())


class ResumeReuse(unittest.TestCase):
    def composer(self, sim):
        from coach.loop import compose
        none = lambda *a, **k: []  # noqa: E731
        return compose.Composer(
            train_sim=sim, twin=sim, score=H.score, worlds=H.all_worlds(), prereg=H.prereg(), policy={},
            apply=H.apply, prompt_hash=H.h, to_md=lambda p: "md", lint=none, tag=none, cluster=none, propose=none,
            verify_quotes=none, make_windows=none, taxonomy={}, base_snapshot={"initial_message": "Hi", "model": "m"})

    def test_a_new_process_reuses_stored_train_conversations(self):
        d = tempfile.mkdtemp()
        inner = StubSimulator(0.0, seed=1, name="platform")
        champ = {"id": "v0", "slot": "bench-A", "paragraphs": H.V0}
        recs, _ = self.composer(transcripts.Recording(inner, transcripts.Store(d))).train(champ)
        runs = len(inner.log)
        again, _ = self.composer(transcripts.Recording(inner, transcripts.Store(d))).train(champ)   # cold cache
        self.assertEqual((len(inner.log), again), (runs, recs))         # no TRAIN run started twice
        fresh, _ = self.composer(transcripts.Recording(inner, transcripts.Store(d))).train(champ, epoch=1)
        self.assertEqual(len(inner.log), runs + len(fresh))             # a new epoch is a new read

    def test_extending_a_finished_run_starts_no_speculation_on_a_known_verdict(self):
        tmp = tempfile.mkdtemp()
        sim, adapter = StubSimulator(p_by_hash({H.h(H.after(GOOD)): 0.95}), seed=7, name="platform"), \
            StubAdapter(paragraphs=H.V0)
        rounds = {1: [GOOD], 2: [BAD]}
        coach, _, _ = H.make(rounds=rounds, sim=sim, adapter=adapter, tmp=tmp)
        coach.run(max_rounds=1)                                         # e.g. the day's run, then --stage
        again, brain, _ = H.make(rounds=rounds, sim=sim, adapter=adapter, tmp=tmp)
        again.run(max_rounds=2)
        r2 = [c for c in brain.calls if c["round"] == 2]
        self.assertEqual([c["speculative"] for c in r2], [False])       # no wasted prepare on the old champion
        self.assertEqual(r2[0]["champion"], H.h(H.after(GOOD)))


def multiset_dupes(calls, baseline):
    got = collections.Counter(C.canonical_json(c) for c in calls)
    base = collections.Counter(C.canonical_json(c) for c in baseline)
    return sum(max(0, n - base.get(k, 0)) for k, n in got.items())


class ResumeBench(unittest.TestCase):
    def test_five_kills_inside_gates_zero_duplicate_writes(self):
        for seed in (0, 1):
            with self.subTest(seed=seed):
                clean, killed = resume_bench(seed=seed, kills=0), resume_bench(seed=seed, kills=5)
                self.assertEqual((clean["kills"], killed["kills"]), (0, 5))
                self.assertEqual(len(killed["kill_points"]), 5)
                self.assertEqual(multiset_dupes(killed["calls"], clean["calls"]), 0)   # 0 duplicate mutating requests
                self.assertEqual(len(killed["calls"]), len(clean["calls"]))
                self.assertEqual(killed["duplicate_runs"], 0)
                self.assertEqual(killed["runs"], clean["runs"])
                self.assertEqual(killed["verdicts"], clean["verdicts"])               # same verdicts
        c0 = resume_bench(seed=0, kills=0)
        self.assertTrue({"KEEP", "ROLLBACK"} <= {v["decision"] for v in c0["verdicts"]})
        self.assertIn("promote", {c["op"] for c in c0["calls"]})                     # promote writes are exercised


class Flags(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp()

    def run_check(self, *extra):
        return cli("run", "--world", "fake", "--check", "--state", self.state, "--until", "14:15", *extra)

    def test_promotion_is_off_by_default(self):
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("promotion: off (default", r.stdout)
        self.assertIn("day cap: $60.00", r.stdout)
        r = self.run_check("--auto-promote")
        self.assertIn("promotion: on", r.stdout)
        from coach.loop.cli import parser
        self.assertFalse(parser().parse_args(["run", "--until", "14:15"]).auto_promote)

    def test_stage_round_runs_with_promotion_off(self):
        r = self.run_check("--stage")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("promotion: off (--stage", r.stdout)
        self.assertIn("labelled LIVE", r.stdout)
        r = self.run_check("--stage", "--auto-promote")
        self.assertEqual(r.returncode, 2)
        self.assertIn("refused", r.stdout)
        self.assertEqual(os.listdir(self.state), [])

    def test_init_calls_v0_check_and_refuses_a_missing_line(self):
        from coach.loop import cli as CLI, wiring
        a = argparse.Namespace(world="fake", check=False, tau=None, state=self.state)
        pol = {"required_lines": ["This call may be recorded for quality purposes."]}
        buf = io.StringIO()
        with mock.patch.object(wiring, "_policy", return_value=(pol, "test")), contextlib.redirect_stdout(buf):
            rc = CLI.cmd_init(a, StubAdapter(), "fake")
        self.assertEqual(rc, 1, buf.getvalue())
        self.assertIn("v0 required lines: FAIL", buf.getvalue())
        self.assertEqual(os.listdir(self.state), [])                     # nothing pre-registered
        r = cli("init", "--world", "fake", "--check", "--state", self.state)
        self.assertIn("v0 required lines: OK", r.stdout)


class StageEndToEnd(unittest.TestCase):
    """run, then run --stage, on --world fake (L1 adapter on assets.fake_hr, real lanes, fake brain). The fake
    platform lives in memory, so both runs share one adapter in one process, as bench/rehearsal.py does."""

    def cmd_run(self, adapter, label, state, *extra):
        from coach.loop import cli as CLI
        a = CLI.parser().parse_args(["run", "--world", "fake", "--until", "+3m", "--state", state, *extra])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = CLI.cmd_run(a, adapter, label)
        return rc, buf.getvalue()

    def test_stage_round_labels_live_promotes_nothing_and_every_cite_resolves(self):
        from coach.loop import wiring
        state = tempfile.mkdtemp()
        env = {"COACH_FAKE_IMPL": "hr", "COACH_LLM": "stub", "COACH_LEDGER": os.path.join(state, "ledger.jsonl")}
        with mock.patch.dict(os.environ, env):
            adapter, label = wiring.build_adapter("fake")
            rc, out = self.cmd_run(adapter, label, state, "--rounds", "1")
            self.assertEqual(rc, 0, out)
            self.assertIn("stopped False (max_rounds)", out)
            self.assertIn("spend: $", out)
            rc, out = self.cmd_run(adapter, label, state, "--stage")
        self.assertEqual(rc, 0, out)
        self.assertIn("stage: round 2", out)
        with open(os.path.join(state, "ledger.jsonl"), encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
        verdicts = [x for x in lines if x["kind"] == "VERDICT"]
        self.assertEqual([x.get("label") for x in verdicts], [None, "LIVE"])
        self.assertNotIn("PROMOTE", [x["kind"] for x in lines])
        tdir = os.path.join(state, "transcripts")
        cites = [c for x in lines for c in (x.get("card") or {}).get("cited", [])]
        self.assertTrue(cites)
        for c in cites:                                                   # B09: every cited run resolves, verbatim
            rec = transcripts.read(tdir, c["req_id"])
            self.assertTrue(any(c["quote"] in t["text"] for t in rec["turns"]), c)


if __name__ == "__main__":
    unittest.main()
