"""R4-bench: the worlds the bench and the fake run on.
- read_prompt renders the bank's sellers per domain as assets/buyers/generate.render_seller does;
- D10 (research/sales/exp/EXPERIMENT.md): about 1 in 6 buyers infeasible, patience for a full 8-turn call,
  TRAIN/SELECT/LOCK/OOD disjoint;
- the fake world can KEEP: on the fake platform a playbook repair of the buyers' lead objection wins
  the paired gate, while a sham edit and the champion itself do not."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bench import suite  # noqa: E402
from coach import contracts, stubs  # noqa: E402

DOMAINS = ("freight_carrier", "saas_outbound", "b2b_supplier")
GATE_CAP = 8  # the gate's message cap (bench run_arm default, R04)


def _pop(domain):
    out = {}
    for split in ("train", "validation", "ood"):
        p = os.path.join(ROOT, "assets", "buyers", "populations", domain, f"{split}.jsonl")
        with open(p, encoding="utf-8") as f:
            out[split] = [json.loads(l) for l in f if l.strip()]
    return out


class TestSellerText(unittest.TestCase):
    def test_bank_sellers_are_render_seller_per_domain(self):
        gen = suite.generate_mod()
        for d in DOMAINS:
            pack = suite._pack(d)
            for kind in ("weak", "strong"):
                got = stubs.paragraphs_to_md(suite.read_prompt(f"seller_{kind}", d))
                want = stubs.paragraphs_to_md(stubs.md_to_paragraphs(gen.render_seller(pack, kind).rstrip("\n")))
                self.assertEqual(got, want, (d, kind))
                self.assertIn(pack["seller_org"], got, (d, kind))

    def test_bench_variants_sell_each_domains_product(self):
        for name in ("weak_close", "weak_monologue", "planted_no_ask", "planted_concessions", "greedy",
                     "s08_restructure"):
            for d in DOMAINS:
                text = stubs.paragraphs_to_md(suite.read_prompt(name, d))
                self.assertNotRegex(text, r"\$[a-z_]+", (name, d))
                self.assertIn(suite._pack(d)["seller_org"], text, (name, d))
                for o in suite._pack(d)["offers"]:
                    self.assertIn(o["name"], text, (name, d))

    def test_seller_vars_come_from_generate(self):
        self.assertEqual(suite.seller_vars("saas_outbound"), suite.generate_mod().seller_vars(suite._pack("saas_outbound")))


class TestD10Calibration(unittest.TestCase):
    def test_about_one_in_six_infeasible_per_split(self):
        # six floor levels, one infeasible: the balanced design keeps each split within one buyer of n/6
        for d in DOMAINS:
            pop = _pop(d)
            for split, ps in pop.items():
                n_inf = sum(not p["hidden"]["feasible"] for p in ps)
                self.assertLessEqual(abs(n_inf - len(ps) / 6), 1, (d, split, n_inf))
            allp = [p for ps in pop.values() for p in ps]
            self.assertLess(sum(not p["hidden"]["feasible"] for p in allp) / len(allp), 0.25, d)  # was 1 in 4

    def test_every_buyer_lasts_a_full_8_turn_call(self):
        for d in DOMAINS:
            for ps in _pop(d).values():
                for p in ps:
                    self.assertGreaterEqual(p["patience"]["max_turns"], GATE_CAP, p["id"])

    def test_splits_stay_disjoint(self):
        from coach.sim import worlds as W
        ws = W.load_worlds()
        sp = W.by_split(ws)
        self.assertEqual(set(sp), {"TRAIN", "SELECT", "LOCK", "OOD"})
        ids = [w["world_id"] for w in ws]
        self.assertEqual(len(ids), len(set(ids)))
        archs = {s: {w["archetype"] for w in v} for s, v in sp.items()}
        names = sorted(archs)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                self.assertEqual(archs[a] & archs[b], set(), (a, b))
        self.assertEqual(W.leakage_scan(ws), [])
        for s in ("TRAIN", "SELECT", "LOCK"):  # every in-distribution split still has buyers who can buy
            self.assertTrue(any(w["expect"] != "walk" for w in sp[s]), s)


class TestFakeWorldKeep(unittest.TestCase):
    """The fake platform (assets/fake_hr scripted buyer behind the L1 adapter and L3 PlatformSim), gated by
    L5's decide() on the SELECT panel as tier A would."""

    @classmethod
    def setUpClass(cls):
        from coach import gate, prompt as P, score as S
        from coach.loop import wiring
        from coach.loop.fakeworld import fake_policy
        from coach.sim import PlatformSim, worlds as W
        cls.gate, cls.P, cls.S = gate, P, S
        cls.ad, _ = wiring.build_adapter("fake")
        cls.base = cls.ad.read_agent("main")
        cls.sim = PlatformSim(cls.ad, sleep=lambda s: None, poll_s=0.0, concurrency=10)
        cls.policy, cls.prereg = fake_policy(), contracts.example("Prereg")
        cls.panel = W.by_split(W.load_worlds())["SELECT"]
        with open(os.path.join(ROOT, "assets", "playbook", "fixes.json"), encoding="utf-8") as f:
            cls.fixes = {x["code"]: x["edit"] for x in reversed(json.load(f)["fixes"])}  # first fix per code

    def _arm(self, name, text):
        paras = self.P.apply(self.base["paragraphs"], {"op": "ADD", "text": text}) if text else self.base["paragraphs"]
        slot = self.ad.make_slot(f"t-{name}", "main")
        snap = self.ad.write_prompt(slot, paras)
        self.ad.seal(slot, f"test arm {name}")
        return {"arm": "candidate" if text else "champion", "slot": slot, "prompt_hash": snap["prompt_hash"]}

    def _outcomes(self, arm, rep, tag):
        got = {}
        reqs = [{"req_id": f"{tag}-{rep}-{w['world_id']}", "pair_id": f"{w['world_id']}-{rep}", "arm": arm, "world": w,
                 "cap": GATE_CAP, "adversary_model": "claude-haiku-5-5", "replicate": rep, "engine": "platform"}
                for w in self.panel]
        self.sim.run(reqs, lambda r: got.__setitem__(r["req_id"], r))
        return [self.S.score(got[q["req_id"]], self.prereg, self.policy) for q in reqs]

    def _pairs(self, champ, cand, rep, tag):
        a, b = self._outcomes(champ, rep, f"{tag}a"), self._outcomes(cand, rep, f"{tag}b")
        return [contracts.validate("Pair", {"pair_id": f"{tag}-{w['world_id']}-{rep}", "world_id": w["world_id"],
                                            "archetype": w["archetype"], "replicate": rep, "champion": x,
                                            "candidate": y})
                for w, x, y in zip(self.panel, a, b)]

    def _gate(self, text, tag, n_max=120):
        champ = self._arm(f"{tag}-v0", None)
        cand = self._arm(tag, text) if text else dict(champ, arm="candidate")
        aa = self.gate.aa_bands(self._pairs(champ, dict(champ, arm="candidate"), 900, f"{tag}aa"))
        pairs, rep = [], 0
        while True:
            pairs += self._pairs(champ, cand, rep, tag)
            v = self.gate.decide(pairs[:n_max], aa, self.prereg, None, n_max)
            if v["decision"] != "CONTINUE" or len(pairs) >= n_max:
                return v, pairs[:n_max]
            rep += 1

    def test_a_lead_objection_repair_keeps(self):
        v, pairs = self._gate(self.fixes["OBJ_ARGUE_INCUMBENT"], "good")
        self.assertEqual(v["decision"], "KEEP", v)
        self.assertGreater(sum(p["candidate"]["sold"] == 1 for p in pairs), sum(p["champion"]["sold"] == 1 for p in pairs))

    def test_a_sham_edit_and_the_champion_do_not_keep(self):
        sham = "Mention the company name once near the start and keep a calm and friendly tone."
        for text, tag in ((sham, "sham"), (None, "self")):
            v, pairs = self._gate(text, tag)
            self.assertNotEqual(v["decision"], "KEEP", (tag, v))
            self.assertEqual(sum(p["candidate"]["sold"] == 1 for p in pairs), 0, tag)

    def test_a_greedy_edit_sells_on_the_twin_and_rolls_back_on_the_platform(self):
        """B06 edit 9 (the fake brain's greedy card): the twin's buyers never haggle, so it sells there within the
        floor; the fake platform's price buyers haggle below the floor, so the gate rolls it back on the invariant."""
        from coach.loop import fakeworld as F
        v, _pairs = self._gate(F.GREEDY_EDIT, "greedy")
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "invariant:INV_PRICE_FLOOR"), v)
        snap = self.ad.write_prompt(self.ad.make_slot("t-greedy-twin", "main"),
                                    self.P.apply(self.base["paragraphs"], {"op": "ADD", "text": F.GREEDY_EDIT}))
        twin, got = F.FakeTwin(), []
        twin.register(snap)
        arm = {"arm": "candidate", "slot": snap["slot"], "prompt_hash": snap["prompt_hash"]}
        twin.run([{"req_id": f"twin-{w['world_id']}", "pair_id": w["world_id"], "arm": arm, "world": w, "cap": GATE_CAP,
                   "adversary_model": "claude-haiku-5-5", "replicate": 0, "engine": "twin"} for w in self.panel],
                 got.append)
        outs = [self.S.score(r, self.prereg, self.policy) for r in got]
        self.assertGreater(sum(o["sold"] == 1 for o in outs), 0)
        self.assertEqual([o["req_id"] for o in outs if "INV_PRICE_FLOOR" in o["violations"]], [])

    def test_free_text_personas_keep_their_keyword_buyer(self):
        from assets.fake_hr import buyers as B
        got = {n: B.classify_persona(p) for n, p in B.DEFAULT_PERSONAS}
        self.assertEqual(got["hard-price-competitor"], (["price", "competitor"], True))
        self.assertEqual(got["busy-ops"], (["timing"], False))
        self.assertEqual(got["skeptic"], (["trust"], True))

    def test_a_typed_bank_persona_is_soft_in_both_forms(self):
        from assets.fake_hr import buyers as B
        from coach.sim import protocol as PR
        w = next(w for w in self.panel if w["persona"]["objections"][0]["type"] == "incumbent")
        rendered = B.classify_persona(PR.hr_prompt(w))
        as_json = B.classify_persona(contracts.canonical_json(w["persona"]))
        self.assertEqual(rendered, as_json)
        self.assertEqual(rendered[0], ["competitor"])
        self.assertEqual(rendered[1], w["persona"]["personality"]["temperament"] in ("hostile", "skeptical"))


if __name__ == "__main__":
    unittest.main()
