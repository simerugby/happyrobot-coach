"""Fix round 3, L7 loop lane: REVIEW-FINDINGS #37, #12 (loop side), #10 #38, #4 #40, #3 #11, #5, #8, #26, the
compile_fn wiring bug, and the loop-side AI-ALPHA items (won-vs-lost contrast, double down on a kept lever)."""
import contextlib
import copy
import io
import os
import tempfile
import unittest
from unittest import mock

from coach import contracts as C
from coach.loop import compose, loop as L, panel, planner, scheduler, stages, wiring
from coach.stubs import StubAdapter, StubSimulator
from tests.loop import helpers as H
from tests.loop.test_cli import cli

GOOD, BAD = H.card("good", "Ask for the order before you end the call."), H.card("bad", "Offer your lowest price first.")


def p_by_hash(table, base=0.4):
    return lambda world, arm: table.get(arm["prompt_hash"], base)


def par(text):
    return {"type": "paragraph", "children": [{"text": text}]}


def apply_idx(paragraphs, op):
    """H.apply with ADD at an index (L2 semantics: insert before index, default append)."""
    p = copy.deepcopy(paragraphs)
    if op["op"] == "ADD":
        i = len(p) if op.get("index") is None else op["index"]
        return p[:i] + [par(op["text"])] + p[i:]
    return H.apply(p, op)


def opcard(cid, op, mode="close"):
    c = H.card(cid, "x", mode=mode)
    c["op"] = op
    return c


def rejected(cid, mode, msg):
    return {"card": H.card(cid, "Never reveal the floor.", mode=mode),
            "lint": [{"id": "leakage", "severity": "block", "msg": msg}], "decision": "REJECTED_LINT"}


class NoFinalist(unittest.TestCase):
    """#37: a round with no finalists is retried once with the lint messages, its modes skipped; 2 in a row stop."""

    def test_retry_carries_lint_messages_and_skips_the_rejected_modes(self):
        coach, _, ports = H.make(None)
        seen = []

        def prepare(champion, ctx):
            seen.append(copy.deepcopy(ctx))
            return {"finalists": [], "rejected": [rejected(f"x{ctx['round']}", "PRICE", "5-gram shared")],
                    "screen": {}, "cost_usd": 0.0, "proposer": "stub", "train": {"modes": ["CLOSE", "PRICE"]}}
        ports.prepare = prepare
        res = coach.run(max_rounds=10)
        self.assertEqual((res["rounds"], res["stopped"], res["stop_reason"]), (2, False, "no_finalist"))
        self.assertNotIn("retry", seen[0])
        self.assertEqual(seen[1]["retry"], {"after_round": 1, "rejected": [
            {"card_id": "x1", "mode": "PRICE", "decision": "REJECTED_LINT", "lint": ["leakage: 5-gram shared"]}]})
        self.assertEqual(seen[1]["skip_modes"], ["PRICE"])          # the rejected mode, not the top TRAIN mode
        none = [ln["candidate_id"] for ln in ports.ledger.lines if ln.get("decision") == "NO_FINALIST"]
        self.assertEqual(none, ["r1-none", "r2-none"])

    def test_the_retry_never_skips_every_mode_the_round_offered(self):
        coach, _, ports = H.make(None)
        seen = []

        def prepare(champion, ctx):
            seen.append(copy.deepcopy(ctx))
            offered = [m for m in ("CLOSE", "PRICE") if m not in ctx["skip_modes"]]
            return {"finalists": [], "rejected": [rejected(f"x{ctx['round']}{m}", m, "5-gram shared") for m in offered],
                    "screen": {}, "cost_usd": 0.0, "proposer": "stub", "train": {"modes": offered}}
        ports.prepare = prepare
        coach.run(max_rounds=10)
        self.assertEqual(seen[1]["skip_modes"], [])                  # skipping both would leave the retry nothing
        self.assertEqual([r["mode"] for r in seen[1]["retry"]["rejected"]], ["CLOSE", "PRICE"])

    def test_one_empty_round_alone_never_stops(self):
        coach, _, _ = H.make(None, {2: [GOOD], 4: [BAD]})
        res = coach.run(max_rounds=4)                                # empty rounds 1 and 3, never 2 in a row
        self.assertEqual(res["stop_reason"], "max_rounds")
        self.assertEqual(len(coach.verdicts), 2)


class AAStage(unittest.TestCase):
    """#12 loop side and #8: the A/A refuses to start the loop on v0 invariant hits or a failed A/A sanity."""

    def setUp(self):
        self.sim = StubSimulator(seed=5, rho=0.5, name="platform", concurrency=8)
        self.coach, self.brain, self.ports = H.make(sim=self.sim)
        self.bands = lambda pairs: C.example("AABands")

    def test_v0_invariant_hits_refuse_the_start(self):
        def score(rec):
            o = H.score(rec)
            if rec["req_id"].endswith(":p0:candidate"):              # one v0 call of the A/A trips the floor
                o["violations"] = ["INV_PRICE_FLOOR"]
            return o
        self.coach.ports.score = score
        with self.assertRaises(stages.AARefused) as e:
            stages.aa(self.coach, self.sim, H.worlds(), self.bands)
        self.assertIn("INV_PRICE_FLOOR x1", str(e.exception))
        self.assertIsInstance(e.exception, wiring.WorldError)       # coach.py prints "refused:" and exits 2
        ev = [ln for ln in self.ports.ledger.lines if ln["kind"] == "ENV_EVENT"]
        self.assertEqual([x["event"] for x in ev], ["aa_refused"])
        self.assertEqual([ln["kind"] for ln in self.ports.ledger.lines], ["AA", "ENV_EVENT"])
        self.assertEqual(stages.invariant_hits([{"champion": {"violations": ["A"]}, "candidate": {"violations": ["A", "B"]}}]),
                         {"A": 2, "B": 1})

    def test_failed_sanity_refuses_and_a_passing_one_returns_the_band(self):
        got = []

        def bad(pairs):
            got.append(len(pairs))
            return {"ok": False, "reason": "aa_imbalance", "aa_L": 31.0}
        with self.assertRaises(stages.AARefused) as e:
            stages.aa(self.coach, self.sim, H.worlds(), self.bands, sanity=bad)
        self.assertIn("aa_imbalance", str(e.exception))
        self.assertEqual(got, [len(H.worlds())])                    # run on the A/A pairs themselves
        coach2, _, _ = H.make(sim=StubSimulator(seed=5, name="platform"))
        bands = stages.aa(coach2, coach2.ports.gate_sim, H.worlds(), self.bands, sanity=lambda p: {"ok": True})
        C.validate("AABands", bands)

    def test_run_refuses_with_exit_2_when_the_sanity_fails(self):
        from coach.loop import cli as CLI
        state = tempfile.mkdtemp()
        env = {"COACH_FAKE_IMPL": "hr", "COACH_LLM": "stub", "COACH_LEDGER": os.path.join(state, "ledger.jsonl")}
        buf = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch("coach.gate.aa_sanity",
                                                         return_value={"ok": False, "reason": "arm_swap"}), \
                contextlib.redirect_stdout(buf):
            rc = CLI.main(["run", "--world", "fake", "--until", "+3m", "--rounds", "1", "--state", state])
        self.assertEqual(rc, 2, buf.getvalue())
        self.assertIn("refused: A/A sanity failed (arm_swap", buf.getvalue())
        self.assertNotIn("verdict:", buf.getvalue())


class Bundles(unittest.TestCase):
    """#10 #38: ops apply in descending index order, a RESTRUCTURE is never bundled, the bundle is linted first."""

    def test_ops_apply_on_the_champions_indices(self):
        champ = [par("p0"), par("p1"), par("p2")]
        cards = [opcard("u", {"op": "UPDATE", "index": 2, "text": "X"}), opcard("r", {"op": "REMOVE", "index": 0}),
                 opcard("a", {"op": "ADD", "index": 1, "text": "Y"}), opcard("e", {"op": "ADD", "text": "Z"})]
        got = L.apply_cards(champ, cards, apply_idx)
        self.assertEqual([p["children"][0]["text"] for p in got], ["Y", "p1", "X", "Z"])
        b = L.make_bundle(cards, champ, apply_idx)
        self.assertEqual(b["op"]["paragraphs"], got)
        with self.assertRaises(ValueError):
            L.make_bundle([cards[0], opcard("s", {"op": "RESTRUCTURE", "paragraphs": [par("q")]})], champ, apply_idx)

    def test_members_drop_restructure_and_a_second_edit_of_one_paragraph(self):
        cards = [opcard("s", {"op": "RESTRUCTURE", "paragraphs": [par("q")]}),
                 opcard("u1", {"op": "UPDATE", "index": 1, "text": "A"}),
                 opcard("u2", {"op": "REMOVE", "index": 1}), opcard("a", {"op": "ADD", "text": "B"})]
        self.assertEqual([c["card_id"] for c in L.bundle_members(cards)], ["u1", "a"])

    def test_a_bundle_never_carries_a_restructure(self):
        s = opcard("s", {"op": "RESTRUCTURE", "paragraphs": [par("q")]})
        a, b = H.card("a", "Ask for the order."), H.card("b", "Read back the terms.")
        coach, _, ports = H.make(None, {1: [s, a, b]}, tier="B")
        coach.run(max_rounds=1)
        cand = [ln for ln in ports.ledger.lines if ln["kind"] == "CANDIDATE"][0]
        self.assertEqual(cand["card"]["bundle_of"], ["a", "b"])

    def test_the_bundle_is_linted_before_the_gate(self):
        a, b, c = H.card("a", "Ask for the order."), H.card("b", "Lead with the price."), H.card("c", "Thank them.")
        coach, _, ports = H.make(None, {1: [a, b, c]}, tier="B")
        calls = []

        def lint_bundle(champion, card):
            calls.append((card["bundle_of"], len(ports.gate_sim.log)))
            return [{"id": "INV_EDIT_SCOPE", "severity": "block", "msg": "bundle too large"}]
        ports.lint_bundle = lint_bundle
        coach.run(max_rounds=1)
        self.assertEqual(calls, [(["a", "b", "c"], 0)])            # linted once, before any gate run
        rej = [ln for ln in ports.ledger.lines if ln.get("decision") == "REJECTED_LINT"]
        self.assertEqual([ln["candidate_id"] for ln in rej], ["bundle-a+b+c"])
        self.assertEqual(rej[0]["lint"][0]["id"], "INV_EDIT_SCOPE")
        gated = [ln for ln in ports.ledger.lines if ln["kind"] == "CANDIDATE" and ln.get("decision") is None]
        self.assertEqual([ln["candidate_id"] for ln in gated], ["a"])   # the top finalist alone

    def test_bisect_tests_the_bundled_members(self):
        s = opcard("s", {"op": "RESTRUCTURE", "paragraphs": [par("q")]})
        a, b = H.card("a", "Ask for the order."), H.card("b", "Lead with the lowest price.")
        table = {H.h(H.after(a, b)): 0.02, H.h(H.after(b)): 0.02, H.h(H.after(a)): 0.5}
        coach, _, _ = H.make(p_by_hash(table, 0.5), {1: [s, a, b]}, tier="B")
        coach.run(max_rounds=1)
        self.assertEqual(coach.verdicts[0]["decision"], "ROLLBACK")
        self.assertEqual(coach.last_bisect, {"culprits": ["b"], "clean": ["a"]})


class GateCoverage(unittest.TestCase):
    """#4 #40: the panel is about n_max/2 scenarios, and each gate hands L5 its own n_min and worlds."""

    def test_panel_and_pairs_per_decision(self):
        self.assertEqual(panel.PER_WORLD, len(wiring.CAPS) * len(wiring.ADVERSARY_MODELS))
        self.assertEqual(panel.spec("s", 120, wiring.CAPS, wiring.ADVERSARY_MODELS)["worlds"], 15)   # 60 scenarios
        self.assertEqual((planner.mean_pairs(120), planner.mean_pairs(50)), (60, 50))
        self.assertEqual(planner.plan(5)["pairs_per_decision"], 60)

    def test_each_gate_carries_its_panel_coverage(self):
        seen = []

        def decide(pairs, aa, prereg, reg, n_max):
            seen.append(copy.deepcopy(prereg["guard"]))
            return H.decide(pairs, aa, prereg, reg, n_max)
        coach, _, ports = H.make(p_by_hash({H.h(H.after(GOOD)): 0.95}), {1: [GOOD]})
        ports.decide = decide
        coach.run(max_rounds=1)
        ws = ports.worlds["SELECT"]
        self.assertTrue(seen)
        for g in seen:
            self.assertEqual(g["n_min"], scheduler.n_scenarios(ws, ports.prereg["caps"], ports.prereg["adversary_models"]))
            self.assertEqual(g["worlds"], sorted(w["world_id"] for w in ws))
            self.assertEqual(g["names"], ports.prereg["guard"])     # the prereg's own guard rides along
        self.assertEqual(ports.prereg["guard"], C.example("Prereg")["guard"])   # the prereg itself is untouched


class FailedPairs(unittest.TestCase):
    """#5: a pair dropped after its re-queue reaches the gate with its failed arm, and is never coverage."""

    def test_dropped_pairs_reach_the_gate_and_block_coverage(self):
        class OneWorldDown(StubSimulator):
            def run(self, reqs, on_done):
                ok = [r for r in reqs if not (r["world"]["world_id"] == "se-walker-0" and r["arm"]["arm"] == "candidate")]
                for r in reqs:
                    if r not in ok:
                        on_done(C.validate("RunRecord", {"req_id": r["req_id"], "status": "env_error", "turns": [],
                                                         "ended_by": "error", "t0": "2026-11-28T10:00:00Z",
                                                         "t1": "2026-11-28T10:00:01Z"}))
                super().run(ok, on_done)
        seen = []

        def keep(pairs, aa, prereg, reg, n_max):
            seen.append(pairs)
            return dict(H.decide(pairs, aa, prereg, reg, n_max), decision="KEEP", reason=None)
        n_sc = len(H.worlds())
        coach, _, ports = H.make(rounds={1: [GOOD]}, sim=OneWorldDown(None, seed=3, name="platform", concurrency=8),
                                 n_max=n_sc + 4)
        ports.decide = keep
        coach.run(max_rounds=1)
        failed = [p for p in seen[-1] if p["candidate"]["sold"] is None]
        self.assertTrue(failed)
        self.assertTrue(all(p["candidate"]["ambiguous"] and p["world_id"] == "se-walker-0" for p in failed))
        for p in failed:
            C.validate("Pair", p)
        # the down world never got a valid pair, so the gate never covered the panel: no KEEP
        self.assertEqual((coach.verdicts[-1]["decision"], coach.verdicts[-1]["reason"]), ("INCONCLUSIVE", "n_max"))


class LockSeal(unittest.TestCase):
    """#3 #11: LOCK seals the shipped prompt into the champion slot; freeze refuses on a hash mismatch."""

    def test_lock_seals_the_ship_and_freeze_checks_it(self):
        worse, better = H.after(BAD), H.after(GOOD)
        coach, _, ports = H.make(lambda w, a: {H.h(worse): 0.1, H.h(better): 0.9}.get(a["prompt_hash"], 0.4))
        out = coach.lock({"id": "bad", "paragraphs": worse}, previous={"id": "good", "paragraphs": better})
        self.assertEqual((out["ship"], out["ship_hash"]), ("good", H.h(better)))
        slot = coach.slots["bench-A"]
        self.assertEqual(ports.adapter.read_agent(slot)["prompt_hash"], H.h(better))
        self.assertEqual(coach.lock_seal()["id"], "good")
        ports.adapter.write_prompt(slot, worse)                      # the slot drifts after LOCK (a manual edit)
        with self.assertRaises(L.FreezeRefused):
            coach.freeze(check=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertIn("LOCK shipped good", coach.freeze(check=True)["refuse"])
        ports.adapter.write_prompt(slot, better)
        with contextlib.redirect_stdout(io.StringIO()):
            prod = coach.freeze(check=False, require_lock=True)
        self.assertEqual(prod["production"]["prompt_hash"], H.h(better))

    def test_no_ship_seals_v0(self):
        coach, _, ports = H.make(lambda w, a: 0.1 if a["prompt_hash"] == H.h(H.after(BAD)) else 0.5)
        out = coach.lock({"id": "bad", "paragraphs": H.after(BAD)})
        self.assertEqual((out["ship"], out["ship_hash"]), ("v0", H.h(H.V0)))
        self.assertEqual(ports.adapter.read_agent(coach.slots["bench-A"])["prompt_hash"], H.h(H.V0))

    def test_without_lock_only_v0_freezes(self):
        coach, _, ports = H.make(p_by_hash({H.h(H.after(GOOD)): 0.95}), {1: [GOOD]})
        coach.run(max_rounds=1)                                      # a KEEP, but no LOCK yet
        self.assertEqual(coach.champion["id"], "good")
        with self.assertRaises(L.FreezeRefused):
            coach.freeze(check=False, require_lock=True)            # an unLOCKed KEEP never reaches production
        none, _, _ = H.make(None)
        none.run(max_rounds=1)                                       # a day without a KEEP: v0 may freeze
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(none.freeze(check=False, require_lock=True)["production"]["prompt_hash"], H.h(H.V0))

    def test_cli_freeze_refuses_before_lock(self):
        state = tempfile.mkdtemp()
        r = cli("freeze", "--world", "fake", "--state", state)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("refused: no LOCK seal", r.stdout)
        r = cli("freeze", "--world", "fake", "--check", "--state", state)
        self.assertEqual(r.returncode, 0)
        self.assertIn("would refuse: no LOCK seal", r.stdout)


class Adversaries(unittest.TestCase):
    """#26: model names are probed before the pilot; a refused name falls back to the platform default."""

    class Refusing(StubAdapter):
        def start(self, slot, scenario_pid, inputs, adversary_model=None):
            self.started = getattr(self, "started", []) + [adversary_model]
            if adversary_model == "claude-sonnet-5-5":
                raise C.Refused("400 adversarialModel: unknown model")
            return super().start(slot, scenario_pid, inputs, adversary_model)

    def test_probe_maps_a_refused_name_to_none_and_is_journaled(self):
        ad = self.Refusing(paragraphs=H.V0)
        coach, _, ports = H.make(adapter=ad)
        w = H.world("tr-prober-0", "prober", "TRAIN")
        models = ["claude-haiku-5-5", "claude-sonnet-5-5"]
        got = stages.adversaries(coach, ad, w, 8, models, lambda world: {}, mode="probe")
        self.assertEqual(got, {"claude-haiku-5-5": "claude-haiku-5-5", "claude-sonnet-5-5": None})
        self.assertEqual(ad.started, models)
        again = stages.adversaries(coach, ad, w, 8, models, lambda world: {}, mode="probe")
        self.assertEqual((again, ad.started), (got, models))         # journaled: no second probe
        ev = [ln for ln in ports.ledger.lines if ln["kind"] == "ENV_EVENT"]
        self.assertEqual([x["event"] for x in ev], ["adversary_fallback"])
        self.assertEqual(stages.adversaries(coach, ad, w, 8, models, None, mode="none"), dict.fromkeys(models))
        mm = wiring.ModelMap(ad, got)
        pid = ad.ensure_panel(coach.v0["slot"], [w], [8], {"mode": "all"})["tr-prober-0@8"]
        mm.start(coach.v0["slot"], pid, {}, "claude-sonnet-5-5")
        self.assertIsNone(ad.started[-1])                            # the platform default, never the refused name
        self.assertEqual(mm.production(), ad.production())           # everything else passes through

    def test_prereg_carries_the_mapping(self):
        from coach.loop.cli import build_prereg
        worlds = {"SELECT": H.worlds(), "TRAIN": H.worlds("TRAIN", 2)}
        pr = build_prereg(StubAdapter(paragraphs=H.V0), worlds, {"n_max": 120}, policy={},
                          platform_models={"claude-sonnet-5-5": None})
        C.validate("Prereg", pr)
        self.assertEqual(pr["guard"]["platform_models"], {"claude-sonnet-5-5": None})


class CompileFn(unittest.TestCase):
    def test_detect_gets_compile_scenario(self):
        from coach.sim import compile_scenario
        with mock.patch.dict(os.environ, {"COACH_FAKE_IMPL": "hr"}):
            adapter, _ = wiring.build_adapter("fake")
        self.assertIs(adapter.compile_fn, compile_scenario)
        captured = {}
        import coach.hr as hr
        orig = hr.detect

        def spy(transport, workflow_id=None, **kw):
            captured.update(kw)
            raise RuntimeError("stop here")
        with mock.patch.dict(os.environ, {"HAPPYROBOT_API_KEY": "k"}), mock.patch.object(hr, "detect", spy):
            with self.assertRaises(RuntimeError):
                wiring.build_adapter("live")
        self.assertIs(captured["compile_fn"], compile_scenario)
        self.assertIs(hr.detect, orig)


class AlphaContrast(unittest.TestCase):
    """AI-ALPHA 1: the digest pairs a lost call's pivot with the won seller line of the same archetype."""

    def rec(self, rid, sold, lines):
        turns = [{"i": i, "role": role, "text": t, "tool_calls": []} for i, (role, t) in enumerate(lines)]
        return {"req_id": rid, "status": "ok", "turns": turns, "ended_by": "buyer_accept" if sold else "buyer_walk",
                "t0": "2026-11-28T10:00:00Z", "t1": "2026-11-28T10:00:01Z"}

    def test_contrast_quotes_the_won_line_and_skips_archetypes_without_a_win(self):
        comp = compose.Composer(
            train_sim=None, twin=None, score=H.score, worlds={}, prereg=H.prereg(), policy={}, apply=H.apply,
            prompt_hash=H.h, to_md=lambda p: "md", lint=None, tag=None, cluster=None, propose=None,
            verify_quotes=None, make_windows=None, taxonomy={}, base_snapshot={})
        recs = [self.rec("w1", 1, [("agent", "Hi"), ("buyer", "Price?"), ("agent", "Shall I book it at 1,900?"),
                                   ("buyer", "ACCEPT 1900")]),
                self.rec("l1", 0, [("agent", "Hi"), ("buyer", "Price?"), ("agent", "It is 1,900."), ("buyer", "WALK")]),
                self.rec("l2", 0, [("agent", "Hi"), ("buyer", "No."), ("agent", "Ok bye."), ("buyer", "WALK")])]
        arch = {"w1": "prober", "l1": "prober", "l2": "walker"}
        tags = [{"req_id": "l1", "pivot_i": 2, "quote": "It is 1,900.", "code": "CLOSE_NO_ASK"},
                {"req_id": "l2", "pivot_i": 2, "quote": "Ok bye.", "code": "CLOSE_NO_ASK"}]
        modes = [{"code": "CLOSE_NO_ASK", "req_ids": ["l1", "l2"]}]
        got = comp.contrast(recs, tags, arch, modes)
        self.assertEqual(got, [{"mode": "CLOSE_NO_ASK", "archetype": "prober",
                                "lost": {"req_id": "l1", "i": 2, "quote": "It is 1,900."},
                                "won": {"req_id": "w1", "i": 2, "quote": "Shall I book it at 1,900?"}}])
        self.assertEqual(compose.won_line(recs[0]), (2, "Shall I book it at 1,900?"))

    def test_the_digest_carries_retry_double_down_and_contrast(self):
        from tests.loop.test_wiring import Composer as CT
        t = CT()
        t.setUp()
        comp, _, _ = t.make(0.5)
        comp(t.champ(), {"round": 3, "keeps": 1, "skip_modes": [], "retry": {"after_round": 2, "rejected": []},
                         "double_down": {"card_id": "g", "mode": "CLOSE_NO_ASK", "op": "ADD"}})
        self.assertEqual(t.digest["retry"]["after_round"], 2)
        self.assertEqual(t.digest["double_down"]["mode"], "CLOSE_NO_ASK")
        self.assertNotIn("contrast", t.digest)                       # every TRAIN call lost: no won line to quote


class AlphaDoubleDown(unittest.TestCase):
    """AI-ALPHA 2: after a KEEP the next round knows the kept lever, and the next bundle carries one card on it."""

    def test_ctx_and_bundle_double_down_on_the_kept_lever(self):
        g = H.card("g", "Ask for the order.", mode="close")
        x1, x2 = H.card("x1", "Confirm the date.", mode="price"), H.card("x2", "Read the terms.", mode="price")
        y = H.card("y", "Thank them.", mode="rapport")
        g2 = H.card("g2", "Ask twice for the order.", mode="close")
        coach, brain, ports = H.make(p_by_hash({H.h(H.after(g)): 0.95}), {1: [g], 2: [x1, x2, y, g2]})
        coach.run(max_rounds=1)
        self.assertEqual(coach.last_keep, {"card_id": "g", "mode": "close", "op": "ADD"})
        ports.tier = "B"                                              # bundles on
        coach.run(max_rounds=2)
        r2 = [c for c in brain.calls if c["round"] == 2 and not c["speculative"]] or \
            [c for c in brain.calls if c["round"] == 2]
        self.assertEqual(r2[-1]["ctx"]["double_down"], {"card_id": "g", "mode": "close", "op": "ADD"})
        cand = [ln for ln in ports.ledger.lines if ln["kind"] == "CANDIDATE" and ln["card"].get("bundle_of")]
        self.assertEqual(cand[0]["card"]["bundle_of"], ["x1", "x2", "g2"])   # g2 swapped in for y


if __name__ == "__main__":
    unittest.main()
