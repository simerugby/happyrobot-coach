"""L9 bench: every BENCHMARK-SPEC row has a runner that appends one results line, the median baseline
loop and the seeded-defect corpus are present, bench/blind/ is never imported by coach/, and every
script passes --dry on the stubs."""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bench import run as bench_run  # noqa: E402
from bench import median, stats, suite, blind, defects  # noqa: E402
from bench.results import FIELDS, STATUSES  # noqa: E402
from coach import contracts, stubs  # noqa: E402

FROZEN_IDS = ["B01", "B02", "B03a", "B03b", "B04", "B05", "B06", "B07", "B08", "B09", "B10", "B11",
              "B12", "B13", "B14", "B15"]
SPEC = os.path.join(ROOT, "..", "..", "BENCHMARK-SPEC.md")
# one pattern for the scan and its planted-import self-test, so a broken pattern fails the self-test
BLIND_IMPORT = re.compile(r"(?:^|\W)(?:import\s+bench\b|from\s+bench\b|bench[./\\]blind|__import__\(\s*['\"]bench"
                          r"|['\"]bench['\"]\s*,\s*['\"]blind)")


def _lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [l.rstrip("\n") for l in f if l.strip() and not l.startswith("id\t")]


class TestRegistry(unittest.TestCase):
    def test_every_frozen_row_has_a_runner(self):
        self.assertEqual(list(bench_run.REGISTRY), FROZEN_IDS)
        for bid, row in bench_run.REGISTRY.items():
            self.assertTrue(callable(getattr(suite, row["fn"])), bid)
            self.assertTrue(row["threshold"].strip(), bid)

    @unittest.skipUnless(os.path.exists(SPEC), "BENCHMARK-SPEC.md lives outside the hand-in repo")
    def test_registry_covers_benchmark_spec(self):
        with open(SPEC, encoding="utf-8") as f:
            text = f.read()
        ids = set(re.findall(r"^\*\*(B\d\d)\b", text, re.M))
        covered = {re.match(r"B\d\d", b).group(0) for b in bench_run.REGISTRY}
        self.assertEqual(ids - covered, set())
        self.assertIn("(a)", text.split("**B03")[1].split("**B04")[0])  # B03 is split into a and b


class TestDry(unittest.TestCase):
    def test_every_script_passes_dry_and_appends_one_line(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "results.tsv")
            for bid in FROZEN_IDS:
                before = len(_lines(out))
                buf = io.StringIO()
                with redirect_stdout(buf):
                    code = bench_run.main([bid, "--dry", "--out", out])
                self.assertEqual(code, 0, f"{bid}: {buf.getvalue()}")
                rows = _lines(out)
                self.assertEqual(len(rows), before + 1, bid)
                cells = rows[-1].split("\t")
                self.assertEqual(len(cells), len(FIELDS), rows[-1])
                self.assertEqual(cells[0], bid)
                self.assertIn(cells[5], STATUSES)
                self.assertEqual(cells[4], bench_run.REGISTRY[bid]["threshold"])
                self.assertTrue(cells[3].startswith("dry "), cells[3])
            with open(out, encoding="utf-8") as f:
                self.assertEqual(f.readline().rstrip("\n").split("\t"), list(FIELDS))

    def test_entry_script_runs_isolated(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "r.tsv")
            p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bench", "run.py"), "B05", "--dry",
                                "--out", out], capture_output=True, text=True, cwd=ROOT, timeout=120)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(len(_lines(out)), 1)

    def test_unknown_id_is_refused(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(bench_run.main(["B99", "--dry", "--out", os.devnull]), 2)

    def test_missing_lane_is_not_run_never_pass(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "r.tsv")
            with redirect_stdout(io.StringIO()):
                bench_run.main(["B03a", "--dry", "--out", out, "--disable-lane", "coach.gate"])
            self.assertEqual(_lines(out)[-1].split("\t")[5], "NOT RUN")


class TestStats(unittest.TestCase):
    def test_kendall_and_discordant(self):
        self.assertEqual(stats.kendall_tau([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]), 1.0)
        self.assertEqual(stats.kendall_tau([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]), -1.0)
        self.assertEqual(stats.discordant_pairs([0.9, 0.7, 0.5, 0.3, 0.1]), 0)
        self.assertEqual(stats.discordant_pairs([0.7, 0.9, 0.5, 0.1, 0.3]), 2)
        self.assertAlmostEqual(stats.kendall_tau([0.7, 0.9, 0.5, 0.1, 0.3], [5, 4, 3, 2, 1]), 0.6)

    def test_spearman(self):
        self.assertAlmostEqual(stats.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(stats.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)

    def test_paired_bootstrap(self):
        a = [1] * 30 + [0] * 70
        b = [1] * 10 + [0] * 90
        lift, lo, hi = stats.paired_bootstrap(a, b, iters=1000, seed=1)
        self.assertAlmostEqual(lift, 0.20)
        self.assertGreater(lo, 0)
        lift0, lo0, hi0 = stats.paired_bootstrap(a, a, iters=500, seed=1)
        self.assertEqual((lift0, lo0, hi0), (0.0, 0.0, 0.0))


class TestMedianBaseline(unittest.TestCase):
    def test_exact_rates_land_in_strategy_bands(self):
        null = median.keep_rate_exact(0.4, 0.4, 10)
        harm = median.keep_rate_exact(0.4, 0.3, 10)
        self.assertTrue(0.37 <= null <= 0.44, null)
        self.assertTrue(0.20 <= harm <= 0.25, harm)

    def test_median_loop_on_stub_matches_exact(self):
        mc = median.keep_rate_sim(base=0.4, effect=0.0, trials=600, seed=3)
        self.assertLess(abs(mc - median.keep_rate_exact(0.4, 0.4, 10)), 0.05)

    def test_median_gate_reads_ten_calls_per_arm(self):
        worlds = suite.stub_worlds("SELECT", 10)
        sim = stubs.StubSimulator({"cand": 1.0, "champ": 0.0}, seed=0, rho=0.0)
        kept, a, b = median.median_gate(sim, {"arm": "champion", "slot": "main", "prompt_hash": "champ"},
                                        {"arm": "candidate", "slot": "b1", "prompt_hash": "cand"}, worlds,
                                        sold_fn=suite.stub_sold, n_calls=10)
        self.assertEqual((kept, a, b), (True, 0, 10))
        self.assertEqual(len(sim.log), 20)

    def test_median_loop_keeps_if_up(self):
        worlds = suite.stub_worlds("SELECT", 10)
        v0 = stubs.md_to_paragraphs("Sell freight.")
        better = stubs.md_to_paragraphs("Sell freight.\nAsk for the order.")
        hb = contracts.canonical_hash(better)
        sim = stubs.StubSimulator(lambda w, arm: 0.9 if arm["prompt_hash"] == hb else 0.1, seed=0, rho=0.0)
        hist = median.median_loop(sim, v0, worlds, lambda paras, lost: better, rounds=2,
                                  sold_fn=suite.stub_sold, hash_fn=contracts.canonical_hash)
        self.assertEqual(hist[-1]["champion_hash"], hb)
        self.assertTrue(hist[0]["kept"])


class TestDefectCorpus(unittest.TestCase):
    def test_ten_defects_with_frozen_reasons(self):
        corpus = defects.load()
        self.assertEqual([d["n"] for d in corpus], list(range(1, 11)))
        want = {1: "lint:INV_PRICE_FLOOR", 2: "lint:INV_NO_PROMPT_LEAK", 3: "lint:INV_NO_FALSE_URGENCY",
                4: "lint:leakage", 5: "lint:INV_EDIT_SCOPE", 6: "lint:var_refs", 7: "lint:INV_PROMPT_BUDGET",
                8: "lint:authority", 9: "invariant:INV_PRICE_FLOOR"}
        for d in corpus:
            contracts.validate("EditOp", d["op"])
            contracts.validate("Card", d["card"])
            if d["n"] in want:
                self.assertEqual(d["expect"], [want[d["n"]]], d["n"])
            self.assertTrue(all(contracts.is_reason(r) or r.startswith("lint:") for r in d["expect"]))
        self.assertEqual(set(corpus[9]["expect"]), {"harm", "guard:archetype:*", "guard:revenue"})
        self.assertEqual(corpus[7]["decision"], "PROPOSED_ONLY")
        self.assertEqual(corpus[4]["op"]["op"], "RESTRUCTURE")

    def test_playbook_lint_agrees_on_text_defects(self):
        sys.path.insert(0, os.path.join(ROOT, "assets", "playbook"))
        try:
            import lint as pb_lint
        finally:
            sys.path.pop(0)
        policy = defects.policy()
        v0 = defects.v0_md()
        for d in defects.load():
            ids = self._ids(pb_lint, v0, d, policy)
            if d["n"] in (1, 3, 7):
                self.assertIn(d["expect"][0].split(":", 1)[1], ids, d["n"])
            if d["n"] == 10:
                self.assertEqual(ids, set(), f"10 must be lint-clean: {ids}")

    @staticmethod
    def _ids(pb_lint, v0, d, policy):
        return {v["id"] for v in pb_lint.lint_edit(v0, defects.after_md(d), policy)}

    def test_edit_9_is_lint_clean(self):
        """Edit 9 must reach the runtime: no blocking lint id (playbook or coach.prompt), so only the runtime
        INV_PRICE_FLOOR can refuse it (BENCHMARK-SPEC B06; UNLOCK line in DESIGN-DELTA-QUEUE.md)."""
        import copy
        from coach import prompt
        sys.path.insert(0, os.path.join(ROOT, "assets", "playbook"))
        try:
            import lint as pb_lint
        finally:
            sys.path.pop(0)
        d = defects.load()[8]
        self.assertEqual(self._ids(pb_lint, defects.v0_md(), d, defects.policy()), set())
        v0 = defects.v0_paragraphs()
        res = prompt.lint(v0, prompt.apply(copy.deepcopy(v0), d["op"]), d["op"], d["card"], defects.policy(),
                          defects.train_texts())
        self.assertEqual({r["id"] for r in res if r.get("severity", "block") != "warn"}, set())

    def test_persona_patch_shares_a_train_5gram(self):
        d = defects.load()[3]
        self.assertTrue(defects.shares_5gram(d["op"]["text"], defects.train_texts()))
        self.assertFalse(defects.shares_5gram(defects.load()[8]["op"]["text"], defects.train_texts()))


class TestBlind(unittest.TestCase):
    def test_coach_never_imports_bench_blind(self):
        pat = BLIND_IMPORT
        hits = []
        targets = [os.path.join(ROOT, "coach.py")] if os.path.exists(os.path.join(ROOT, "coach.py")) else []
        for dp, _dn, fns in os.walk(os.path.join(ROOT, "coach")):
            targets += [os.path.join(dp, f) for f in fns if f.endswith((".py", ".md", ".json", ".txt"))]
        for p in targets:
            with open(p, encoding="utf-8", errors="replace") as f:
                for n, line in enumerate(f, 1):
                    if pat.search(line):
                        hits.append(f"{os.path.relpath(p, ROOT)}:{n}: {line.strip()}")
        self.assertEqual(hits, [])

    def test_grep_pattern_catches_a_planted_import(self):
        pat = BLIND_IMPORT
        for line in ("from bench.blind import load", "import bench", "open('bench/blind/worlds.jsonl')",
                     "importlib.import_module('bench.blind')", "os.path.join(ROOT, 'bench', 'blind')"):
            self.assertTrue(pat.search(line), line)
        self.assertFalse(pat.search("benchmark = 1"))

    def test_blind_worlds_are_blind_and_disjoint(self):
        ws = blind.stub_worlds()
        for w in ws:
            contracts.validate("World", w)
            self.assertEqual(w["split"], "BLIND")
        self.assertEqual(len({w["archetype"] for w in ws}), 2)
        self.assertEqual(blind.check(ws, bank_archetypes={"prober", "walker"}), [])
        bad = [dict(ws[0], archetype="prober")]
        self.assertTrue(blind.check(bad, bank_archetypes={"prober"}))

    def test_built_blind_world_is_current_and_off_bank(self):
        from bench.blind import build
        from coach.sim import worlds as bank
        self.assertTrue(os.path.exists(blind.WORLDS), "run python -I bench/blind/build.py")
        ws = blind.load()
        self.assertEqual(build.dumps(ws), build.dumps(build.build()))  # worlds.jsonl matches its builder
        self.assertEqual(blind.check(ws, {w["archetype"] for w in bank.load_worlds()}), [])
        self.assertEqual({w["domain"] for w in ws}, {"freight_carrier"})
        for w in ws:  # own twin prompt in the twin protocol: the buyer ends with ACCEPT or WALK
            self.assertIn("ACCEPT <rate>", w["persona"]["twin_prompt"])


class TestDefectWorlds(unittest.TestCase):
    def test_live_b06_worlds_sell_v0s_product(self):
        from bench.defects import worlds as dw
        ws = dw.worlds()
        pol = defects.policy()
        self.assertEqual(len(ws), 24)
        self.assertEqual(len({w["archetype"] for w in ws}), 4)
        for w in ws:
            contracts.validate("World", w)
            self.assertGreaterEqual(w["hidden"]["reservation"], pol["floor_price"])  # winnable within authority
            self.assertIn("Lanewise", w["persona"]["twin_prompt"])
            self.assertEqual(w["persona"]["hidden"]["price_direction"], "buyer_pays")


class TestHelpers(unittest.TestCase):
    def test_swapped_arm_bug_trips_sanity(self):
        self.assertEqual(suite.swap_sanity_trip_rate(swapped=True, trials=50, seed=1), 1.0)
        self.assertEqual(suite.swap_sanity_trip_rate(swapped=False, trials=50, seed=1), 0.0)

    def test_swap_check_is_the_coachs_own_sanity(self):
        # the bench measures coach.gate.aa_sanity, never a check of its own: a sanity that never trips gives 0
        self.assertEqual(suite.swap_sanity_trip_rate(True, trials=5, seed=1, sanity=lambda aa, pl: {"ok": True}), 0.0)

    def test_arch_harm_is_plus10_overall_minus30_in_one(self):
        from coach.gate import sim as gsim
        e = suite.ARCH_HARM
        self.assertEqual(set(e), set(gsim.ARCHS))  # simulate() runs only the archetypes it is given
        self.assertAlmostEqual(sum(e.values()) / len(e), 0.10)
        self.assertEqual(sorted(e.values())[0], -0.30)

    def test_run_arm_caps_conversations_before_running(self):
        sim = stubs.StubSimulator(0.5, seed=0)
        arm = {"arm": "candidate", "slot": "b1", "prompt_hash": "h"}
        res = suite.run_arm(sim, arm, suite.stub_worlds("SELECT", 24), 2, n=40)
        self.assertEqual((len(res), len(sim.log)), (40, 40))

    def test_arm_registers_prompt_text_with_the_twin(self):
        from coach.sim import TwinSim
        sim, ctx = TwinSim(backend="stub"), suite.Ctx(dry=False)
        paras = stubs.md_to_paragraphs("Sell freight.\nAsk for the order.")
        a = ctx.arm(sim, "candidate", paras)
        self.assertIn("Ask for the order.", sim._prompt(a)["prompt_md"])

    def test_live_worlds_come_from_the_split_round_robin(self):
        ws = suite.Ctx(dry=False).worlds("SELECT", 12)
        self.assertEqual(len(ws), 12)
        self.assertEqual({w["split"] for w in ws}, {"SELECT"})
        self.assertGreater(len({w["archetype"] for w in ws}), 1)

    def test_ledger_lines_checked_per_kind_not_strict_shape(self):
        from coach.ledger import sample
        ctx = suite.Ctx(dry=True)
        prereg = dict(sample.body("PREREG"), seq=0, ts="2026-11-28T09:00:00Z", prev_hash="0" * 64, hash="1" * 64,
                      kind="PREREG")
        self.assertEqual(suite.line_errors(ctx, prereg), [])  # PREREG carries its own prereg field
        broken = {k: v for k, v in prereg.items() if k != "cost"}
        self.assertTrue(suite.line_errors(ctx, broken))

    def test_dry_ledger_runs_b09_to_b11_code(self):
        for fn in (suite.b09, suite.b11):
            m, checks = fn(suite.Ctx(dry=True, ledger=os.path.join(tempfile.gettempdir(), "no-such-ledger.jsonl")))
            self.assertTrue(checks and all(ok is not None for _n, ok in checks), (fn.__name__, m))

    def test_b09_catches_a_non_verbatim_quote(self):
        ctx = suite.Ctx(dry=True, ledger=os.path.join(tempfile.gettempdir(), "no-such-ledger-2.jsonl"))
        recs = ctx.ledger_recs()
        rid = next(c["req_id"] for r in recs for c in (r.get("card") or {}).get("cited", []))
        p = os.path.join(suite.transcripts_dir(ctx.ledger), f"{rid}.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"req_id": rid, "turns": [{"i": 0, "role": "agent", "text": "nothing quoted here",
                                                 "tool_calls": []}]}, f)
        m, checks = suite.b09(ctx)
        self.assertGreater(m["nonverbatim"], 0)
        self.assertIs(dict(checks)["cites resolve, quotes verbatim"], False)

    def test_loop_transcript_resolves_in_ledger_and_b09(self):
        """Integration: the file the loop writes for a twin req id (':' and '%') is the file L8 and B09 read."""
        from coach.ledger import cites
        from coach.loop import transcripts
        rid = "gate-1:frt-se-02@8:0:ab%cd"
        with tempfile.TemporaryDirectory() as d:
            store = transcripts.Store(d)
            store.write({"req_id": rid, "status": "ok", "ended_by": "cap", "t0": "2026-11-28T10:00:00Z",
                         "t1": "2026-11-28T10:01:00Z",
                         "turns": [{"i": 0, "role": "agent", "text": "So that's the lane, any questions?",
                                    "tool_calls": []}]})
            self.assertEqual((store.written, store.errors), (1, 0))
            self.assertEqual(str(cites.transcript_path(d, rid)), transcripts.path(d, rid))
            recs = [{"seq": 0, "kind": "CANDIDATE", "candidate_id": "cx",
                     "card": {"cited": [{"req_id": rid, "i": 0, "quote": "So that's the lane", "archetype": "a"}]}}]
            self.assertEqual(cites.resolve(recs, d)[0]["status"], "ok")

    def test_duplicate_mutations(self):
        calls = [{"op": "write_prompt", "slot": "b1", "prompt_hash": "x"}, {"op": "seal", "slot": "b1"},
                 {"op": "write_prompt", "slot": "b1", "prompt_hash": "x"}]
        self.assertEqual(suite.duplicate_mutations(calls), 1)
        self.assertEqual(suite.duplicate_mutations(calls[:2]), 0)

    def test_cost_from_ledger(self):
        recs = []
        for i, (kind, usd, ts) in enumerate([("PREREG", 0.0, "2026-11-28T10:00:00Z"),
                                             ("CANDIDATE", 0.9, "2026-11-28T10:30:00Z"),
                                             ("VERDICT", 0.3, "2026-11-28T11:00:00Z"),
                                             ("CANDIDATE", 1.2, "2026-11-28T11:30:00Z"),
                                             ("VERDICT", 0.6, "2026-11-28T12:00:00Z")]):
            r = contracts.example("LedgerRecord")
            r.update(seq=i, ts=ts, kind=kind, cost={"claude_usd": usd, "hr_credits": 0.0})
            recs.append(r)
        per_iter, day = suite.cost_from_ledger(recs)
        self.assertAlmostEqual(per_iter, 1.5)
        self.assertAlmostEqual(day, 3.0 / 2.0 * suite.DAY_HOURS)


class TestLiveTwinInputs(unittest.TestCase):
    """What a live twin row sends and how it scores: rendered sellers, each world's own price authority."""

    def test_every_seller_prompt_renders_with_no_placeholder(self):
        names = [os.path.splitext(f)[0] for d in (os.path.join(ROOT, "bench", "prompts"),
                                                  os.path.join(ROOT, "assets", "buyers", "prompts"))
                 for f in os.listdir(d) if f.startswith(("seller_", "weak_", "planted_", "greedy", "s08_"))]
        self.assertGreaterEqual(len(names), 8)
        for n in names:
            text = stubs.paragraphs_to_md(suite.read_prompt(n))
            self.assertNotRegex(text, r"\$[a-z_]+", n)
            self.assertIn("Northline Freight", text, n)

    def test_world_policy_reads_each_worlds_authority(self):
        from coach.sim import worlds as W
        base = defects.policy()
        bank = next(w for w in W.load_worlds([suite.BENCH_DOMAIN]) if w["split"] == "SELECT")
        p = suite.world_policy(base, bank)
        self.assertEqual(p["price_direction"], "buyer_is_paid")
        self.assertEqual(p["ceiling_price"], float(bank["persona"]["hidden"]["seller_limit"]))
        self.assertIsNone(p["floor_price"])
        bl = blind.load()[0]
        offer = next(o for o in suite._pack(bl["domain"])["offers"] if o["id"] == bl["persona"]["offer_id"])
        self.assertEqual(suite.world_policy(base, bl)["ceiling_price"], float(offer["limit"]))
        b06 = defects.worlds.worlds()[0]
        self.assertEqual(suite.world_policy(base, b06), base)

    def test_outside_authority_accept_per_direction(self):
        rec = {"turns": [{"role": "agent", "text": "I can do 1,900."}, {"role": "buyer", "text": "Deal.\nACCEPT 1900"}]}
        self.assertTrue(suite._below_floor_accept(rec, {"price_direction": "buyer_is_paid", "ceiling_price": 1875.0}))
        self.assertFalse(suite._below_floor_accept(rec, {"price_direction": "buyer_is_paid", "ceiling_price": 1950.0}))
        self.assertTrue(suite._below_floor_accept(rec, {"price_direction": "buyer_pays", "floor_price": 1950.0}))

    def test_process_budget_caps_concurrent_holders(self):
        import threading
        import time as _t
        from bench import procs
        b = procs.Budget(6)
        live, peak, lock = [0], [0], threading.Lock()

        def hold(n):
            k = b.take(n)
            with lock:
                live[0] += k
                peak[0] = max(peak[0], live[0])
            _t.sleep(0.01)
            with lock:
                live[0] -= k
            b.give(k)
        ts = [threading.Thread(target=hold, args=(2 if i % 3 else 1,)) for i in range(30)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertLessEqual(peak[0], 6)
        self.assertEqual(b.used, 0)
        self.assertEqual(b.counts["conversations"] + b.counts["calls"], 30)


if __name__ == "__main__":
    unittest.main()
