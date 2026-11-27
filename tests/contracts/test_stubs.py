"""coach.stubs: the three stand-ins are deterministic, emit only valid records and honour the frozen interfaces."""
import os
import tempfile
import unittest

from coach import contracts as C
from coach import llm
from coach.stubs import StubAdapter, StubLLM, StubMiss, StubSimulator, md_to_paragraphs, paragraphs_to_md


def world(wid="w1", reservation=100.0):
    w = C.example("World")
    w.update(world_id=wid)
    w["hidden"]["reservation"] = reservation
    return w


def req(rid, ph, wid="w1", rep=0, engine="twin", cap=8):
    return {"req_id": rid, "pair_id": f"p-{wid}-{rep}", "arm": {"arm": "candidate", "slot": "s", "prompt_hash": ph},
            "world": world(wid), "cap": cap, "adversary_model": "claude-haiku-5-5", "replicate": rep,
            "engine": engine}


def run_all(sim, reqs):
    out = []
    sim.run(reqs, out.append)
    return out


class Simulator(unittest.TestCase):
    def test_records_are_valid_and_deterministic(self):
        reqs = [req(f"r{i}", "hA", wid=f"w{i % 5}", rep=i) for i in range(40)]
        a, b = run_all(StubSimulator(seed=3), reqs), run_all(StubSimulator(seed=3), reqs)
        self.assertEqual(a, b)
        for r in a:
            C.validate("RunRecord", r)
            self.assertEqual(r["ended_by"] in ("buyer_accept", "buyer_walk"), True)
            last_buyer = [t for t in r["turns"] if t["role"] == "buyer"][-1]["text"]
            self.assertEqual(last_buyer.startswith("ACCEPT"), r["ended_by"] == "buyer_accept")
        self.assertNotEqual(a, run_all(StubSimulator(seed=4), reqs))

    def test_bernoulli_rate_per_prompt_hash(self):
        sim = StubSimulator({"good": 0.8, "bad": 0.2}, seed=1, rho=0.0)
        reqs = [req(f"{ph}{i}", ph, wid=f"w{i}", rep=i) for ph in ("good", "bad") for i in range(400)]
        recs = run_all(sim, reqs)
        rate = {ph: sum(r["ended_by"] == "buyer_accept" for r in recs if r["req_id"].startswith(ph)) / 400
                for ph in ("good", "bad")}
        self.assertAlmostEqual(rate["good"], 0.8, delta=0.06)
        self.assertAlmostEqual(rate["bad"], 0.2, delta=0.06)

    def test_world_specific_rate_and_callable(self):
        sim = StubSimulator({("w1", "h"): 1.0, ("w2", "h"): 0.0}, seed=0)
        self.assertTrue(sim.sold(world("w1"), {"prompt_hash": "h"}, 0))
        self.assertFalse(sim.sold(world("w2"), {"prompt_hash": "h"}, 0))
        sim = StubSimulator(lambda w, a: 1.0 if a["prompt_hash"] == "x" else 0.0)
        self.assertTrue(sim.sold(world(), {"prompt_hash": "x"}, 0))

    def test_rho_correlates_arms(self):
        def agree(rho):
            sim = StubSimulator(0.5, seed=9, rho=rho)
            n = 0
            for i in range(600):
                w = world(f"w{i}")
                n += sim.sold(w, {"prompt_hash": "A"}, 0) == sim.sold(w, {"prompt_hash": "B"}, 0)
            return n / 600
        self.assertGreater(agree(1.0), 0.99)
        self.assertAlmostEqual(agree(0.0), 0.5, delta=0.07)

    def test_platform_engine_errors_and_cap(self):
        rec = run_all(StubSimulator(1.0), [req("r1", "h", engine="platform")])[0]
        self.assertEqual(rec["platform"]["outputs"]["outcome"], "success")
        self.assertEqual(rec["platform"]["outputs"]["amount"], 100.0)
        recs = run_all(StubSimulator(error_rate=1.0), [req("r2", "h")])
        self.assertEqual((recs[0]["status"], recs[0]["ended_by"]), ("env_error", "error"))
        rec = run_all(StubSimulator(1.0), [req("r3", "h", cap=1)])[0]
        self.assertEqual(rec["ended_by"], "cap")
        with self.assertRaises(C.ContractError):
            run_all(StubSimulator(), [dict(req("r4", "h"), engine="cloud")])

    def test_replay_keeps_prefix_byte_equal(self):
        sim = StubSimulator(0.5, seed=2)
        rec = run_all(sim, [req("r1", "h")])[0]
        arm = {"arm": "candidate", "slot": "s", "prompt_hash": "h2"}
        reps = sim.replay(rec, 3, arm, 5)
        self.assertEqual(len(reps), 5)
        self.assertEqual(len({r["req_id"] for r in reps}), 5)
        for r in reps:
            C.validate("RunRecord", r)
            self.assertEqual(C.canonical_json(r["turns"][:3]), C.canonical_json(rec["turns"][:3]))
        again = sim.replay(rec, 3, arm, 5)  # the clock moves on; content is seeded
        self.assertEqual([(r["turns"], r["ended_by"]) for r in reps], [(r["turns"], r["ended_by"]) for r in again])
        with self.assertRaises(KeyError):
            StubSimulator().replay(rec, 1, arm, 1)
        self.assertEqual(set(sim.capacity()), {"concurrency", "pairs_per_min"})


class Adapter(unittest.TestCase):
    def test_full_loop(self):
        ad = StubAdapter(sim=StubSimulator(1.0, name="platform"))
        d = ad.describe()
        for k in ("mode", "engine", "cluster", "workflow_id", "prompt_pid", "agent_pid", "northstars", "tools",
                  "outputs", "spec_hash"):
            self.assertIn(k, d)
        main = ad.read_agent("main")
        C.validate("Snapshot", main)
        slot = ad.make_slot("bench-B1", "main")
        self.assertEqual(ad.make_slot("bench-B1", "main"), slot)           # idempotent by name
        new = main["paragraphs"] + md_to_paragraphs("Ask for the order before you end the call.")
        snap = ad.write_prompt(slot, new)
        self.assertEqual(snap["paragraphs"], new)
        self.assertNotEqual(snap["prompt_hash"], main["prompt_hash"])
        self.assertEqual(snap["counters"]["node-prompt"], 2)
        self.assertTrue(ad.seal(slot, "add close step"))
        panel = ad.ensure_panel(slot, [world("w1"), world("w2")], [8, 20], {"mode": "all"})
        self.assertEqual(set(panel), {"w1@8", "w1@20", "w2@8", "w2@20"})
        self.assertEqual(ad.ensure_panel(slot, [world("w1")], [8], {"mode": "all"})["w1@8"], panel["w1@8"])
        h = ad.start(slot, panel["w1@8"], {"company_name": "Acme"})
        [p] = ad.poll(slot, [h])
        self.assertTrue(p["terminal"])
        self.assertEqual(set(p), {"handle", "terminal", "result_state", "target_run_id", "error"})
        rec = ad.fetch(h)
        C.validate("RunRecord", rec)
        self.assertEqual(rec["ended_by"], "buyer_accept")
        case = ad.extract_case(h, rec["turns"][2]["message_id"])
        res = ad.run_case(slot, case, 3)
        self.assertEqual(len(res), 3)
        self.assertEqual(set(res[0]), {"passed", "output_messages", "judge_reasoning"})
        prev = ad.production()
        promo = ad.promote(slot)
        self.assertEqual((promo["kind"], promo["previous_id"]), ("deploy", prev["main_id"]))
        self.assertEqual(ad.production()["prompt_hash"], snap["prompt_hash"])
        back = ad.rollback(promo)
        self.assertEqual(back["main_id"], prev["main_id"])
        self.assertEqual(back["prompt_hash"], prev["prompt_hash"])
        self.assertEqual(back["traffic"], [{"id": prev["main_id"], "pct": 100}])
        self.assertIn("write_prompt", [c["op"] for c in ad.calls])

    def test_refusals(self):
        ad = StubAdapter()
        with self.assertRaises(C.Refused):
            ad.write_prompt("main", ad.read_agent("main")["paragraphs"])  # main is protected
        slot = ad.make_slot("s", "main")
        with self.assertRaises(C.Refused):
            ad.write_prompt(slot, [{"type": "heading"}])
        with self.assertRaises(C.Refused):
            ad.seal(slot, "x" * 513)
        ad.write_prompt(slot, md_to_paragraphs("changed"))
        with self.assertRaises(C.Refused):
            ad.promote(slot)                                               # unsealed changes
        with self.assertRaises(C.Refused):
            ad.start(slot, "sc-404", {})

    def test_fork_drops_working_changes(self):
        ad = StubAdapter()
        a = ad.make_slot("a", "main")
        ad.write_prompt(a, md_to_paragraphs("sealed text"))
        ad.seal(a, "one")
        ad.write_prompt(a, md_to_paragraphs("working text"))
        b = ad.make_slot("b", a)
        self.assertEqual(paragraphs_to_md(ad.read_agent(b)["paragraphs"]), "sealed text")

    def test_engine_v2_promote_is_a_human_step_and_versions_mode(self):
        ad = StubAdapter(engine="v2")
        s = ad.make_slot("s", "main")
        self.assertEqual(ad.promote(s)["kind"], "human_step")
        ad = StubAdapter(mode="versions")
        s = ad.make_slot("s", "main")
        self.assertEqual(ad.promote(s)["kind"], "publish")

    def test_polls_and_fault_injection(self):
        ad = StubAdapter(polls_to_finish=2)
        s = ad.make_slot("s", "main")
        pid = ad.ensure_panel(s, [world()], [8], {"mode": "all"})["w1@8"]
        h = ad.start(s, pid, {})
        self.assertFalse(ad.poll(s, [h])[0]["terminal"])
        with self.assertRaises(C.Transient):
            ad.fetch(h)
        self.assertTrue(ad.poll(s, [h])[0]["terminal"])
        ad.fetch(h)
        ad.fail_next(C.RateLimited(5), times=2, ops={"start"})
        for _ in range(2):
            with self.assertRaises(C.RateLimited):
                ad.start(s, pid, {})
        ad.start(s, pid, {})
        ad.fail_next(C.Conflict, ops={"write_prompt"})
        with self.assertRaises(C.Conflict):
            ad.write_prompt(s, md_to_paragraphs("x"))
        self.assertEqual(ad.poll(s, ["h-404"])[0]["error"], "not found")

    def test_hash_fn_is_injectable(self):
        ad = StubAdapter(hash_fn=lambda paras: f"n{len(paras)}")
        self.assertEqual(ad.read_agent("main")["prompt_hash"], "n3")

    def test_plate_round_trip(self):
        md = "Hi {{inputs.company_name}}, this is {{agent.name}}.\n\nBye"
        self.assertEqual(paragraphs_to_md(md_to_paragraphs(md)), md)


class Llm(unittest.TestCase):
    def test_recorded_reply_by_request_hash(self):
        s = StubLLM()
        k = s.add("hello", "claude-haiku-5-5", "sys", [{"role": "user", "content": "hi"}])
        r = s.complete("claude-haiku-5-5", "sys", [{"role": "user", "content": "hi"}])
        self.assertEqual((r["text"], r["backend"]), ("hello", "stub"))
        self.assertEqual(s.calls[0]["key"], k)
        self.assertEqual(set(r["usage"]), {"in", "out", "cache_read"})
        with self.assertRaises(StubMiss):
            s.complete("claude-haiku-5-5", "sys", [{"role": "user", "content": "other"}])

    def test_sequence_queue_fn_default(self):
        s = StubLLM()
        s.add(["one", "two"], "claude-haiku-5-5", "s", "q")
        self.assertEqual([s.complete("claude-haiku-5-5", "s", "q")["text"] for _ in range(3)], ["one", "two", "two"])
        self.assertEqual(StubLLM(queue=["a"]).complete("claude-haiku-5-5", "s", "q")["text"], "a")
        self.assertEqual(StubLLM(fn=lambda req: req["model"]).complete("claude-opus-5-5", "s", "q")["text"],
                         "claude-opus-5-5")
        self.assertEqual(StubLLM(default={"x": 1}).complete("claude-haiku-5-5", "s", "q")["json"], {"x": 1})

    def test_save_load_and_env_file(self):
        s = StubLLM()
        s.add("saved", "claude-haiku-5-5", "s", "q")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "stub.json")
            s.save(p)
            self.assertEqual(StubLLM.load(p).complete("claude-haiku-5-5", "s", "q")["text"], "saved")
            old = {k: os.environ.get(k) for k in ("COACH_LLM", "COACH_LLM_STUB")}
            try:
                os.environ.update(COACH_LLM="stub", COACH_LLM_STUB=p)
                llm.set_stub(None)
                self.assertEqual(llm.complete("claude-haiku-5-5", "s", "q")["text"], "saved")
            finally:
                llm.set_stub(None)
                for k, v in old.items():
                    os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


if __name__ == "__main__":
    unittest.main()
