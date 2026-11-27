"""L3 compile_scenario against the vendored e2e-scenarios schema, and PlatformSim on StubAdapter."""
import unittest

from assets.fake_hr import spec
from coach import contracts as C
from coach.contracts import RateLimited, Transient
from coach.sim import PlatformSim, compile_scenario, worlds
from coach.stubs import StubAdapter

from .helpers import H

OP = "POST /branches/{branch_id}/e2e-scenarios"
PID = "3f2b8c1e-9a4d-4c6b-8e2f-1a2b3c4d5e6f"
GRADINGS = ({"mode": "all"}, {"mode": "by_category", "categories": ["notes", "tool"]},
            {"mode": "selected", "northstar_persistent_ids": [PID]})


class TestCompileScenario(unittest.TestCase):
    def test_every_world_and_cap_validates_against_the_vendored_schema(self):
        schema = spec.body_schema(OP)
        self.assertIsNotNone(schema)
        n = 0
        for w in worlds.load_worlds():
            for cap in (8, 20):
                for g in GRADINGS:
                    body = compile_scenario(w, cap, g, agent_pid=PID)
                    self.assertEqual(spec.validate(body, schema), [], w["world_id"])
                    n += 1
        self.assertEqual(n, 180 * 2 * 3)

    def test_fields(self):
        w = next(w for w in worlds.load_worlds() if w["world_id"] == "frt-tr-01")
        b = compile_scenario(w, 8, {"mode": "all"})
        self.assertEqual(spec.validate(b, spec.body_schema(OP)), [])
        self.assertEqual((b["name"], b["maxAdversaryMessages"], b["respectBusinessHours"]), ("frt-tr-01@8", 8, False))
        self.assertEqual(b["openingMessage"], w["opening"])
        self.assertNotIn("OUTCOME", b["adversarialPrompt"])
        self.assertIn("ACCEPT <", b["adversarialPrompt"])
        self.assertEqual(b["gradingScope"], {"mode": "all"})
        self.assertEqual(compile_scenario(w, 8, {"mode": "all"}), b, "deterministic")
        self.assertEqual(compile_scenario(w, 20, {"mode": "all"}, adversary_model=H)["adversarialModel"], H)
        with self.assertRaises(ValueError):
            compile_scenario(w, 0, {"mode": "all"})


def req(w, rid, slot, prompt_hash, cap=8):
    return {"req_id": rid, "pair_id": "p" + rid, "arm": {"arm": "candidate", "slot": slot, "prompt_hash": prompt_hash},
            "world": w, "cap": cap, "adversary_model": H, "replicate": 0, "engine": "platform"}


class CountingAdapter(StubAdapter):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.inflight, self.peak = set(), 0

    def start(self, slot, scenario_pid, inputs, adversary_model=None):
        h = super().start(slot, scenario_pid, inputs, adversary_model)
        self.inflight.add(h)
        self.peak = max(self.peak, len(self.inflight))
        return h

    def fetch(self, handle):
        rec = super().fetch(handle)
        self.inflight.discard(handle)
        return rec


class TestPlatformSim(unittest.TestCase):
    def setUp(self):
        self.ad = CountingAdapter(polls_to_finish=2)
        self.slot = self.ad.make_slot("bench-B1", "main")
        self.ph = self.ad.read_agent(self.slot)["prompt_hash"]
        self.ws = [w for w in worlds.load_worlds() if w["split"] == "SELECT"][:5]
        self.slept = []
        self.sim = PlatformSim(self.ad, concurrency=2, sleep=self.slept.append, poll_s=1.0)

    def test_run_keeps_to_capacity_and_maps_records(self):
        reqs = [req(w, f"q{i}", self.slot, self.ph, cap=8 if i % 2 else 20) for i, w in enumerate(self.ws)]
        out = []
        self.sim.run(reqs, out.append)
        self.assertEqual(sorted(r["req_id"] for r in out), sorted(r["req_id"] for r in reqs))
        for r in out:
            self.assertEqual(C.errors("RunRecord", r), [])
            self.assertIn("platform", r)
        self.assertLessEqual(self.ad.peak, 2)
        self.assertEqual(self.sim.name, "platform")
        self.assertEqual(self.sim.capacity()["concurrency"], 2)
        keys = set(self.ad.panels[self.slot])
        self.assertEqual(keys, {f"{r['world']['world_id']}@{r['cap']}" for r in reqs})
        self.assertFalse(any(r["respectBusinessHours"] for r in self.ad.runs.values()))

    def test_rate_limit_and_transient_are_retried_not_counted(self):
        self.ad.fail_next(RateLimited(3.0), times=1, ops={"start"})
        self.ad.fail_next(Transient("502"), times=1, ops={"poll"})
        out = []
        self.sim.run([req(self.ws[0], "q0", self.slot, self.ph)], out.append)
        self.assertEqual([r["status"] for r in out], ["ok"])
        self.assertIn(3.0, self.slept)

    def test_persistent_failure_becomes_one_env_error(self):
        self.ad.fail_next(Transient("down"), times=99, ops={"start"})
        out = []
        self.sim.run([req(self.ws[0], "q0", self.slot, self.ph)], out.append)
        self.assertEqual([(r["status"], r["ended_by"]) for r in out], [("env_error", "error")])
        self.assertEqual(C.errors("RunRecord", out[0]), [])

    def test_a_dead_poll_times_out_as_one_env_error(self):
        self.ad.fail_next(Transient("poll down"), times=10 ** 6, ops={"poll"})
        sim = PlatformSim(self.ad, concurrency=2, sleep=self.slept.append, poll_s=1.0, max_polls=5)
        out = []
        sim.run([req(self.ws[0], "q0", self.slot, self.ph)], out.append)
        self.assertEqual([(r["status"], r["ended_by"]) for r in out], [("env_error", "timeout")])
        self.assertEqual(len(self.slept), 5 * 3 + 4)  # 5 rounds of 3 retries, 4 waits between rounds, then stop

    def test_a_panel_that_never_comes_up_gives_env_errors_not_a_crash(self):
        self.ad.fail_next(Transient("down"), times=99, ops={"ensure_panel"})
        out = []
        self.sim.run([req(w, f"q{i}", self.slot, self.ph) for i, w in enumerate(self.ws[:3])], out.append)
        self.assertEqual(sorted((r["req_id"], r["status"]) for r in out),
                         [("q0", "env_error"), ("q1", "env_error"), ("q2", "env_error")])

    def test_replay_is_a_custom_eval_at_the_pivot(self):
        out = []
        self.sim.run([req(self.ws[0], "q0", self.slot, self.ph)], out.append)
        rec = out[0]
        pivot = 2
        arm = {"arm": "candidate", "slot": self.slot, "prompt_hash": self.ph}
        reps = self.sim.replay(rec, pivot, arm, 3)
        self.assertEqual(len(reps), 3)
        for r in reps:
            self.assertEqual(C.errors("RunRecord", r), [])
            self.assertEqual(C.canonical_json(r["turns"][:pivot]), C.canonical_json(rec["turns"][:pivot]))
            self.assertEqual(len(r["turns"]), pivot + 1)
            self.assertEqual(r["turns"][pivot]["role"], "agent")
            self.assertIn(r["platform"]["result_state"], ("passed", "failed"))
        ops = [c["op"] for c in self.ad.calls]
        self.assertEqual(ops.count("extract_case"), 1)
        self.assertEqual(ops.count("run_case"), 1)


if __name__ == "__main__":
    unittest.main()
