"""L3 PlatformSim fix round (REVIEW-FINDINGS #20 #22 #30 #31, D8): adapter errors become env_error records,
auth refusals abort, polls are capped by the scenario timeout, a stop request ends the batch, and a hung run
is cancelled (with the state read back) only when cancelling is switched on."""
import unittest

from coach import contracts as C
from coach.contracts import Conflict, Mismatch, Refused, Transient
from coach.hr import FakeTransport, detect
from coach.sim import PlatformSim, worlds
from coach.sim.platform import StopRequested, TIMEOUT_S
from coach.stubs import StubAdapter

from .helpers import H
from .test_platform import req


def refused(status):
    e = Refused(f"{status} refused")
    e.status = status
    return e


class Base(unittest.TestCase):
    def setUp(self):
        self.ad = StubAdapter(polls_to_finish=2)
        self.slot = self.ad.make_slot("bench-B1", "main")
        self.ph = self.ad.read_agent(self.slot)["prompt_hash"]
        self.ws = [w for w in worlds.load_worlds() if w["split"] == "SELECT"][:4]
        self.slept = []

    def sim(self, **kw):
        kw.setdefault("sleep", self.slept.append)
        kw.setdefault("poll_s", 1.0)
        return PlatformSim(self.ad, concurrency=2, **kw)

    def reqs(self, n=3):
        return [req(w, f"q{i}", self.slot, self.ph) for i, w in enumerate(self.ws[:n])]


class TestAdapterErrors(Base):
    # #22: an HRError on any step is one env_error record, never a crash of the batch
    def test_hr_errors_on_start_poll_fetch_are_env_errors(self):
        for exc, op in ((refused(400), "start"), (Conflict("409"), "start"), (Mismatch("x"), "start"),
                        (refused(404), "poll"), (refused(400), "fetch"), (KeyError("scenarioRunId"), "start")):
            self.setUp()
            self.ad.fail_next(exc, times=1, ops={op})
            out = []
            self.sim().run(self.reqs(), out.append)
            st = sorted(r["status"] for r in out)
            self.assertEqual(len(out), 3, (exc, op))
            self.assertIn("env_error", st, (exc, op))
            self.assertIn("ok", st, (exc, op))
            for r in out:
                self.assertEqual(C.errors("RunRecord", r), [])

    def test_hr_error_on_ensure_panel_is_env_errors(self):
        self.ad.fail_next(refused(400), times=1, ops={"ensure_panel"})
        out = []
        self.sim().run(self.reqs(2), out.append)
        self.assertEqual([r["status"] for r in out], ["env_error", "env_error"])

    # #22: 401/403 abort: the key is wrong and every later call would fail the same way
    def test_auth_refusals_abort(self):
        for status in (401, 403):
            for op in ("start", "poll", "fetch", "ensure_panel"):
                self.setUp()
                self.ad.fail_next(refused(status), times=1, ops={op})
                with self.assertRaises(Refused, msg=(status, op)):
                    self.sim().run(self.reqs(1), lambda r: None)


class TestStopsAndCaps(Base):
    # #20: the default poll cap follows the scenario timeout, never an hour
    def test_default_poll_cap_follows_the_scenario_timeout(self):
        sim = PlatformSim(self.ad, poll_s=5.0, sleep=lambda s: None)
        self.assertLessEqual(sim.max_polls * sim.poll_s, TIMEOUT_S + 300)
        self.assertGreaterEqual(sim.max_polls * sim.poll_s, TIMEOUT_S)

    # #31: a requested stop ends the batch at the next poll round
    def test_should_stop_ends_the_batch(self):
        self.ad.polls_to_finish = 10 ** 6
        flag, out = {"stop": False}, []

        def sleep(s):
            self.slept.append(s)
            if len(self.slept) >= 3:
                flag["stop"] = True
        sim = self.sim(sleep=sleep, should_stop=lambda: flag["stop"])
        with self.assertRaises(StopRequested):
            sim.run(self.reqs(), out.append)
        self.assertEqual(out, [], "nothing undecided is delivered")
        self.assertLess(len(self.slept), 6)
        self.assertTrue(issubclass(StopRequested, Transient), "the runner's storm path turns it into Stopped")

    def test_request_stop_ends_the_batch(self):
        self.ad.polls_to_finish = 10 ** 6
        sim = self.sim()
        sim.sleep = lambda s: (self.slept.append(s), sim.request_stop())
        with self.assertRaises(StopRequested):
            sim.run(self.reqs(1), lambda r: None)
        sim.clear_stop()
        self.ad.polls_to_finish = 1
        out = []
        sim.run([req(self.ws[1], "q9", self.slot, self.ph)], out.append)
        self.assertEqual([r["status"] for r in out], ["ok"])


class WallClockAdapter:
    """A run ends after `need` poll intervals of wall time (counted in sleeps), not after a number of polls."""

    def __init__(self, clock, need):
        self.clock, self.need, self.t0, self.n = clock, need, {}, 0

    def ensure_panel(self, slot, worlds_, caps, grading):
        return {f"{w['world_id']}@{c}": "pid-" + w["world_id"] for w in worlds_ for c in caps}

    def start(self, slot, pid, inputs, adversary_model=None):
        self.n += 1
        h = f"h{self.n}"
        self.t0[h] = self.clock[0]
        return h

    def poll(self, slot, handles):
        return [{"handle": h, "terminal": self.clock[0] - self.t0[h] >= self.need(h), "result_state": "passed",
                 "target_run_id": None, "error": None} for h in handles]

    def fetch(self, handle):
        rec = C.example("RunRecord")
        rec["req_id"] = handle
        return rec


class TestPollCapIsWallTime(Base):
    # #20: the cap is the scenario timeout in wall time; rounds that end without a sleep (a neighbour finished)
    # take no time, so they must not use up a slow run's polls
    def test_quick_neighbours_do_not_time_out_a_slow_run(self):
        clock = [0]
        ad = WallClockAdapter(clock, need=lambda h: 8 if h == "h1" else 0)

        def sleep(s):
            clock[0] += 1
        ws = (self.ws * 4)[:13]
        reqs = [req(w, f"q{i}", self.slot, self.ph) for i, w in enumerate(ws)]
        out = []
        PlatformSim(ad, concurrency=2, poll_s=1.0, max_polls=10, sleep=sleep).run(reqs, out.append)
        by = {r["req_id"]: (r["status"], r["ended_by"]) for r in out}
        self.assertEqual(len(out), 13)
        self.assertEqual(by["q0"][0], "ok", f"the slow run timed out after {clock[0]} intervals")

    def test_a_hung_run_still_times_out_at_the_cap(self):
        clock = [0]
        ad = WallClockAdapter(clock, need=lambda h: 10 ** 6)
        out = []
        PlatformSim(ad, concurrency=2, poll_s=1.0, max_polls=10, sleep=lambda s: clock.__setitem__(0, clock[0] + 1)
                    ).run([req(self.ws[0], "q0", self.slot, self.ph)], out.append)
        self.assertEqual([(r["status"], r["ended_by"]) for r in out], [("env_error", "timeout")])
        self.assertLessEqual(clock[0], 10)


def fake_sim(mode="branches", **kw):
    t = FakeTransport(mode=mode)
    a = detect(t, sleep=lambda s: None, poll_interval=0.0)
    slot = a.make_slot("bench-B1", "main")
    ph = a.read_agent(slot)["prompt_hash"]
    return t, a, slot, ph, PlatformSim(a, sleep=lambda s: None, poll_s=0.0, **kw)


class TestOnTheFake(unittest.TestCase):
    def setUp(self):
        self.ws = [w for w in worlds.load_worlds() if w["split"] == "SELECT"][:2]

    # #30: a start whose reply is lost is adopted: one platform run per request
    def test_lost_start_reply_makes_one_run(self):
        for mode in ("branches", "versions"):
            t, a, slot, ph, sim = fake_sim(mode)
            op = ("POST /branches/{branch_id}/e2e-scenarios/{scenario_persistent_id}/run" if mode == "branches"
                  else "POST /e2e-scenarios/{scenario_id}/run")
            t.fake.lose_reply(op)
            out = []
            sim.run([req(self.ws[0], "q0", slot, ph)], out.append)
            self.assertEqual([r["status"] for r in out], ["ok"], mode)
            self.assertEqual(len(t.fake.e2e_runs), 1, mode)

    # D8 + #20: a hung run times out; cancel only when switched on, and the state is read back
    def test_hung_run_times_out_and_cancel_is_opt_in(self):
        for cancel in (False, True):
            t, a, slot, ph, sim = fake_sim(max_polls=4, cancel_stuck=cancel)
            t.fake.hang_e2e()
            out = []
            sim.run([req(self.ws[0], "q0", slot, ph)], out.append)
            self.assertEqual([(r["status"], r["ended_by"]) for r in out], [("env_error", "timeout")])
            cancels = [p for m, p, _, _ in t.sent if p.endswith("/cancel")]
            self.assertEqual(bool(cancels), cancel)
            if cancel:
                self.assertEqual(sim.cancelled[-1]["state"], "canceled")
                self.assertTrue(any(m == "GET" and p.startswith("/runs/") and p.count("/") == 2
                                    for m, p, _, _ in t.sent), "state read back after the cancel")

    # #2 end to end: a graded loss is a scored outcome, not a dropped pair
    def test_a_failed_grade_reaches_the_runner_as_ok(self):
        t, a, slot, ph, sim = fake_sim()

        def lose(agent, scenario, rng):
            return {"messages": [{"role": "assistant", "content": "hi"}, {"role": "user", "content": "no"}],
                    "outcome": {"outcome": "no_sale"}, "remarks": [], "result_state": "failed"}
        t.fake.conversation = lose
        out = []
        sim.run([req(self.ws[0], "q0", slot, ph)], out.append)
        self.assertEqual([(r["status"], r["platform"]["result_state"]) for r in out], [("ok", "failed")])


if __name__ == "__main__":
    unittest.main()
