"""L7 wiring: the per-round SELECT panel, the pilot and A/A stages, the round composer, the deadline, the
journal replay that lock uses, and `coach.py run` / `lock` end to end on the fake world."""
import copy
import datetime as dt
import json
import os
import tempfile
import unittest

from coach import contracts as C
from coach.loop import compose, panel, scheduler, stages
from coach.loop.cli import _hhmm, build_prereg, deadline
from coach.stubs import StubAdapter, StubSimulator
from tests.loop import helpers as H
from tests.loop.test_cli import cli

GOOD = H.card("good", "Ask for the order before you end the call.")
CAPS, ADVS = [8, 20], ["claude-haiku-5-5", "claude-sonnet-5-5"]


def p_by_hash(table, base=0.4):
    return lambda world, arm: table.get(arm["prompt_hash"], base)


def bank(per_arch=(8, 6, 4)):
    return [H.world(f"se-{a}-{i}", a) for a, n in zip(H.ARCHS, per_arch) for i in range(n)]


class Panel(unittest.TestCase):
    def test_allocation_is_proportional_and_covers_every_archetype(self):
        q = panel.allocate({"a": 10, "b": 6, "c": 2}, 9)
        self.assertEqual(sum(q.values()), 9)
        self.assertTrue(all(v >= 1 for v in q.values()))
        self.assertGreaterEqual(q["a"], q["b"])
        self.assertGreaterEqual(q["b"], q["c"])
        self.assertEqual(panel.allocate({"a": 3, "b": 1}, 10), {"a": 3, "b": 1})   # never more than exist

    def test_sample_is_deterministic_stratified_and_fits_n_max(self):
        ws = bank()
        spec = panel.spec(panel.seed_for("h" * 64), 40, CAPS, ADVS)
        self.assertEqual(spec["worlds"], 5)                    # #4 #40: about n_max/2 = 20 scenarios, 4 per world
        a, b = panel.sample(ws, spec["worlds"], spec["seed"], "r1"), panel.sample(ws, spec["worlds"], spec["seed"], "r1")
        self.assertEqual([w["world_id"] for w in a], [w["world_id"] for w in b])
        self.assertEqual({w["archetype"] for w in a}, set(H.ARCHS))
        self.assertLessEqual(scheduler.n_scenarios(a, CAPS, ADVS), 40 // 2)
        c = panel.sample(ws, spec["worlds"], spec["seed"], "r2")
        self.assertNotEqual([w["world_id"] for w in a], [w["world_id"] for w in c])
        other = panel.sample(ws, spec["worlds"], panel.seed_for("g" * 64), "r1")
        self.assertNotEqual([w["world_id"] for w in a], [w["world_id"] for w in other])

    def test_coverage_is_reported_across_rounds(self):
        ws = bank()
        p = panel.Panel(ws, panel.spec("s1", 40, CAPS, ADVS))
        p("r1")
        first = p.coverage()["worlds_seen"]
        for r in range(2, 8):
            p(f"r{r}")
        cov = p.coverage()
        self.assertEqual(cov["worlds_total"], len(ws))
        self.assertGreater(cov["worlds_seen"], first)
        self.assertEqual(cov["seed"], "s1")

    def test_prereg_carries_the_panel_seed(self):
        worlds = {"SELECT": bank(), "TRAIN": H.worlds("TRAIN", 2)}
        pr = build_prereg(StubAdapter(paragraphs=H.V0), worlds, {"n_max": 120}, policy={"floor_price": 1})
        C.validate("Prereg", pr)
        ps = pr["guard"]["panel"]
        self.assertEqual(ps["seed"], panel.seed_for(pr["splits_hash"]))
        self.assertEqual((ps["rule"], ps["max_pairs"], ps["worlds"]), ("stratified_by_archetype_and_floor", 120, 15))

    def _gate(self, use_panel):
        table = {H.h(H.after(GOOD)): 0.95}
        coach, _, ports = H.make(p_by_hash(table, 0.3), {1: [GOOD]}, n_max=40)
        ports.prereg.update(caps=CAPS, adversary_models=ADVS)
        ports.worlds["SELECT"] = bank()          # 18 worlds x 4 = 72 scenarios > n_max 40
        if use_panel:
            ports.panel = panel.Panel(ports.worlds["SELECT"], panel.spec("seed", 40, CAPS, ADVS))
        coach.run(max_rounds=1)
        return coach.verdicts[-1], ports

    def test_full_select_cannot_keep_but_the_panel_can(self):
        v, _ = self._gate(False)
        self.assertEqual((v["decision"], v["reason"]), ("INCONCLUSIVE", "n_max"))
        v, ports = self._gate(True)
        self.assertEqual(v["decision"], "KEEP")
        self.assertLessEqual(v["pairs"], 40)
        self.assertEqual({p for p in ports.panel.seen} <= {w["world_id"] for w in bank()}, True)


class Stages(unittest.TestCase):
    def test_pilot_times_one_batch_and_sets_n_max(self):
        sim = StubSimulator(seed=3, name="platform", concurrency=8)
        coach, _, ports = H.make(sim=sim)
        ticks = iter([100.0, 130.0])                       # 30 s for the batch
        res = stages.pilot(coach, sim, H.worlds(), CAPS, ADVS, clock=lambda: next(ticks))
        n = max(len(CAPS) * len(ADVS), 4)
        self.assertEqual(res["pairs"], n)
        self.assertAlmostEqual(res["tau"], n / 0.5)
        self.assertEqual((res["tier"], res["n_max"]), ("A", 120))
        self.assertEqual(res["cadence"]["batch_pairs"], 4)
        runs = len(sim.log)
        again = stages.pilot(coach, sim, H.worlds(), CAPS, ADVS, clock=lambda: 0.0)
        self.assertEqual((again, len(sim.log)), (res, runs))   # journaled: never re-run

    def test_slow_pilot_lands_in_tier_b_with_a_smaller_n_max(self):
        sim = StubSimulator(seed=3, name="platform", concurrency=8)
        coach, _, _ = H.make(sim=sim)
        ticks = iter([0.0, 120.0])                          # 4 pairs in 2 min: tau 2
        res = stages.pilot(coach, sim, H.worlds(), CAPS, ADVS, clock=lambda: next(ticks))
        self.assertEqual((res["tier"], res["n_max"]), ("B", 50))

    def test_aa_measures_the_band_before_any_candidate(self):
        sim = StubSimulator(seed=5, rho=0.5, name="platform", concurrency=8)
        coach, brain, ports = H.make(sim=sim)
        ws = H.worlds()
        bands = stages.aa(coach, sim, ws, lambda pairs: dict(C.example("AABands"), pairs=len(pairs)))
        C.validate("AABands", bands)
        self.assertEqual(bands["pairs"], scheduler.n_scenarios(ws, ports.prereg["caps"], ports.prereg["adversary_models"]))
        aa_lines = [ln for ln in ports.ledger.lines if ln["kind"] == "AA"]
        self.assertEqual(len(aa_lines), 1)
        self.assertEqual(aa_lines[0]["candidate_id"], "v0")
        self.assertFalse(brain.calls)                       # no candidate was prepared
        runs = len(sim.log)
        stages.aa(coach, sim, ws, lambda pairs: C.example("AABands"))
        self.assertEqual((len(sim.log), len(aa_lines)), (runs, 1))
        self.assertEqual(len([ln for ln in ports.ledger.lines if ln["kind"] == "AA"]), 1)


class Composer(unittest.TestCase):
    def setUp(self):
        self.cards = {"c1": H.card("c1", "Ask for the order."), "c2": H.card("c2", "Name the next step."),
                      "c3": H.card("c3", "You may change the price."), "c4": H.card("c4", "Confirm the date.")}
        self.calls = {"tag": 0, "propose": 0}

    def make(self, twin_p):
        train = StubSimulator(0.0, seed=1, name="platform")                 # every TRAIN call is lost
        twin = StubSimulator(twin_p, seed=2, name="twin")

        def tag(recs, taxonomy, llm_fn=None, log=None):
            self.calls["tag"] += 1
            return [{"req_id": r["req_id"], "triage": "agent", "loss": "process", "stage": "close", "pivot_i": 2,
                     "code": "CLOSE_NO_ASK", "note": "", "quote": r["turns"][2]["text"]} for r in recs]

        def cluster(tags, arch):
            return [{"code": "CLOSE_NO_ASK", "count": len(tags), "agent_share": 1.0,
                     "req_ids": sorted(t["req_id"] for t in tags), "archetypes": sorted(set(arch.values()))}]

        def propose(snap, modes, windows, digest, n=8, **kw):
            self.calls["propose"] += 1
            C.validate("Snapshot", snap)
            self.digest = digest
            return [copy.deepcopy(c) for c in self.cards.values()]

        def lint(before, after, op, card, policy, texts, records=None):
            return [{"id": "authority", "severity": "block", "msg": "price"}] if card["card_id"] == "c3" else []

        def windows(recs, tags, arch):
            return [{"req_id": t["req_id"], "archetype": arch[t["req_id"]], "mode": t["code"], "pivot_i": 2,
                     "turns": []} for t in tags]
        return compose.Composer(
            train_sim=train, twin=twin, score=H.score, worlds=H.all_worlds(), prereg=H.prereg(), policy={},
            apply=H.apply, prompt_hash=H.h, to_md=lambda p: "md", lint=lint, tag=tag, cluster=cluster,
            propose=propose, verify_quotes=lambda c, r, a: [], make_windows=windows, taxonomy={},
            base_snapshot={"initial_message": "Hi", "model": "m"}), train, twin

    def champ(self):
        return {"id": "v0", "slot": "bench-A", "paragraphs": H.V0, "prompt_hash": H.h(H.V0)}

    def test_round_composes_train_tag_cluster_propose_lint_race(self):
        best = H.h(H.after(self.cards["c2"]))
        comp, train, twin = self.make(lambda w, arm: 0.9 if arm["prompt_hash"] == best else 0.2)
        out = comp(self.champ(), {"round": 2, "keeps": 1, "skip_modes": []})
        self.assertEqual([r["decision"] for r in out["rejected"]], ["PROPOSED_ONLY"])        # authority edit
        self.assertEqual(out["finalists"][0]["card_id"], "c2")                               # race winner first
        self.assertEqual({c["card_id"] for c in out["finalists"]}, {"c1", "c2", "c4"})
        for cid, s in out["screen"].items():
            C.validate("LedgerRecord", {"seq": 0, "ts": "2026-11-28T10:00:00Z", "prev_hash": "0", "hash": "1",
                                        "kind": "CANDIDATE", "engine": "twin", "tier": "A", "decided_by": "gate@x",
                                        "cost": {"claude_usd": 0.0, "hr_credits": 0.0}, "screen": s})
        self.assertGreater(out["screen"]["c2"]["twin"]["n"], out["screen"]["c1"]["twin"]["n"])  # halving 3->1
        self.assertEqual(self.digest["lost"], len(H.all_worlds()["TRAIN"]))
        json.dumps(out)                                                                       # journal-safe

    def test_train_runs_once_per_champion_and_skipped_modes_drop(self):
        comp, train, twin = self.make(0.5)
        comp(self.champ(), {"round": 1, "keeps": 0, "skip_modes": []})
        runs = len(train.log)
        out = comp(self.champ(), {"round": 2, "keeps": 0, "skip_modes": ["CLOSE_NO_ASK"]})
        self.assertEqual(len(train.log), runs)
        self.assertEqual(out["finalists"], [])
        self.assertEqual(self.calls["propose"], 1)                     # no mode left: no proposer call


class Deadline(unittest.TestCase):
    def test_until_forms(self):
        now = dt.datetime(2026, 11, 28, 23, 58, 30)
        self.assertEqual(deadline("+3m", now), dt.datetime(2026, 11, 29, 0, 1, 30))
        self.assertEqual(deadline("+2h", now), dt.datetime(2026, 11, 29, 1, 58, 30))
        self.assertEqual(deadline("14:15", now), dt.datetime(2026, 11, 28, 14, 15, 0))
        for bad in ("25:99", "3m", "+", "+3s"):
            with self.subTest(bad=bad), self.assertRaises(Exception):
                _hhmm(bad)

    def test_a_deadline_after_midnight_still_runs(self):
        t = iter(["2026-11-28T23:59:00", "2026-11-29T00:00:30", "2026-11-29T00:02:00"])
        coach, brain, _ = H.make(rounds={1: [GOOD], 2: [H.card("g2", "Confirm.")], 3: [H.card("g3", "Thank.")]},
                                 clock=lambda: next(t))
        res = coach.run(until=dt.datetime(2026, 11, 29, 0, 1))
        self.assertEqual(res["rounds"], 2)


class Replay(unittest.TestCase):
    def test_replay_rebuilds_state_with_no_new_run_or_write(self):
        table = {H.h(H.after(GOOD)): 0.95}
        tmp = tempfile.mkdtemp()
        sim = StubSimulator(p_by_hash(table), seed=7, rho=0.5, name="platform", concurrency=8)
        adapter = StubAdapter(paragraphs=H.V0)
        rounds = {1: [GOOD], 2: [H.card("g2", "Thank the buyer.")]}
        coach, _, _ = H.make(rounds=rounds, sim=sim, adapter=adapter, tmp=tmp)
        coach.run(max_rounds=2)
        runs, calls = len(sim.log), list(adapter.calls)
        again, brain, _ = H.make(rounds=rounds, sim=sim, adapter=adapter, tmp=tmp)
        res = again.replay()
        self.assertEqual(res["rounds"], 2)
        self.assertEqual(again.champion["id"], coach.champion["id"])
        self.assertEqual([c["id"] for c in again.history], [c["id"] for c in coach.history])
        self.assertEqual(again.verdicts, coach.verdicts)
        self.assertEqual((len(sim.log), adapter.calls), (runs, calls))
        self.assertFalse(brain.calls)                                   # no prepare, no speculation


class EndToEnd(unittest.TestCase):
    """coach.py run and lock on --world fake: L1 adapter on assets.fake_hr, real lanes, FakeTwin, fake brain."""

    def test_run_then_lock_on_the_fake_world(self):
        state = tempfile.mkdtemp()
        env = {"COACH_FAKE_IMPL": "hr", "COACH_LEDGER": os.path.join(state, "ledger.jsonl")}
        r = cli("run", "--world", "fake", "--until", "+3m", "--rounds", "1", "--state", state, env_extra=env)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        for k in ("pilot:", "tier A", "prereg:", "aa:", "verdict:", "select coverage:"):
            self.assertIn(k, out)
        with open(os.path.join(state, "prereg.json"), encoding="utf-8") as f:
            seed = json.load(f)["prereg"]["guard"]["panel"]["seed"]
        with open(os.path.join(state, "ledger.jsonl"), encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
        self.assertEqual([x["kind"] for x in lines[:2]], ["PREREG", "AA"])
        self.assertEqual(lines[0]["prereg"]["guard"]["panel"]["seed"], seed)
        self.assertIn("VERDICT", [x["kind"] for x in lines])
        r2 = cli("lock", "--world", "fake", "--state", state, env_extra=env)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("replay: 1 rounds", r2.stdout)
        with open(os.path.join(state, "ledger.jsonl"), encoding="utf-8") as f:
            after = [json.loads(x) for x in f if x.strip()]
        self.assertEqual(after[:len(lines)], lines)                          # replay wrote nothing ...
        self.assertEqual({x["kind"] for x in after[len(lines):]} - {"LOCK"}, set())   # ... lock adds only LOCK
        self.assertLessEqual(len(after) - len(lines), 2)                     # two LOCK uses at most

    def test_lock_without_a_run_refuses(self):
        r = cli("lock", "--world", "fake", "--state", tempfile.mkdtemp(), env_extra={"COACH_FAKE_IMPL": "hr"})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("run `run` first", r.stdout)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
