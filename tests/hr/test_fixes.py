"""L1 hr fix round (REVIEW-FINDINGS #2 #20 #21 #22 #23 #24 #25 #27 #28 #30 #32 #33 #34, D8), on the fake world
with the shim's fault injections: lost replies, hung runs, errored-but-pending runs, blank variables."""
import os
import unittest
import uuid
from unittest import mock

from assets.fake_hr.fake import ApiError
from coach.contracts import Refused, Transient
from coach.hr import FakeTransport, RestTransport, VersionsAdapter, detect, probe, subset

from .test_hr import good_paragraphs, run_to_end, world

ADAPTER_KW = ("live_wait_polls",)


def make(mode="branches", **kw):
    """test_hr.make, plus adapter keywords split off from the fake's."""
    ak = {k: kw.pop(k) for k in ADAPTER_KW if k in kw}
    t = FakeTransport(mode=mode, **kw)
    slept = []
    a = detect(t, sleep=slept.append, poll_interval=0.0, **ak)
    a.slept = slept
    return t, a


RUN_OP_B = "POST /branches/{branch_id}/e2e-scenarios/{scenario_persistent_id}/run"
RUN_OP_V = "POST /e2e-scenarios/{scenario_id}/run"


def conv(result_state=None, n=4, outcome="no_sale", raise_=False):
    """A fake_hr conversation hook: n alternating messages, the prompt output `outcome`, an optional grade."""
    def fn(agent, scenario, rng):
        if raise_ and scenario.get("name") != "live":  # the seeded production calls still work
            raise RuntimeError("buyer model crashed")
        msgs = [{"role": "assistant" if i % 2 == 0 else "user", "content": f"m{i}"} for i in range(n)]
        out = {"messages": msgs, "outcome": {"outcome": outcome}, "remarks": []}
        if result_state:
            out["result_state"] = result_state
        return out
    return fn


def panel_pid(a, slot="main", cap=8, w=None):
    return a.ensure_panel(slot, [w or world()], [cap], {"mode": "all"})[f"{(w or world())['world_id']}@{cap}"]


class Modes:
    mode = "branches"

    def run_op(self):
        return RUN_OP_B if self.mode == "branches" else RUN_OP_V

    # #2: result_state is the grade; only error_code (or a cancel) is an env_error
    def test_failed_and_audit_failed_grades_are_outcomes(self):
        for grade in ("failed", "audit_failed"):
            t, a = make(self.mode, conversation=conv(grade), e2e_latency_polls=0)
            h, st = run_to_end(a, "main", panel_pid(a))
            self.assertTrue(st["terminal"])
            rec = a.fetch(h)
            self.assertEqual((rec["status"], rec["platform"]["result_state"]), ("ok", grade), grade)
            self.assertNotEqual(rec["ended_by"], "error")

    def test_error_code_is_env_error(self):
        t, a = make(self.mode, conversation=conv(raise_=True), e2e_latency_polls=0)
        h, st = run_to_end(a, "main", panel_pid(a))
        self.assertTrue(st["terminal"] and st["error"], st)
        rec = a.fetch(h)
        self.assertEqual((rec["status"], rec["ended_by"]), ("env_error", "error"))

    # #27: a run with no agent turn is never scored
    def test_empty_transcript_is_env_error(self):
        t, a = make(self.mode, conversation=conv("passed", n=0), e2e_latency_polls=0)
        h, _ = run_to_end(a, "main", panel_pid(a))
        self.assertEqual(a.fetch(h)["status"], "env_error")

    # #20: error_code ends a run whose result_state never leaves waiting
    def test_error_code_ends_a_pending_run(self):
        t, a = make(self.mode, e2e_latency_polls=0)
        pid = panel_pid(a)
        t.fake.error_pending(code="runtime_timeout")
        h = a.start("main", pid, {})
        st = a.poll("main", [h])[0]
        self.assertEqual(st["result_state"], "waiting")
        self.assertTrue(st["terminal"], st)
        self.assertIn("runtime_timeout", st["error"])
        self.assertEqual(a.fetch(h)["status"], "env_error")

    # #22 #23: the extras degrade, they never crash a fetch or drop a good run
    def test_unreadable_credits_and_outputs_do_not_drop_the_run(self):
        t, a = make(self.mode, e2e_latency_polls=0)
        t.fake.inject("server_error", op="GET /billing/usage/runs/{run_id}", times=None, status=500)
        t.fake.inject("server_error", op="GET /runs/{run_id}/outputs/{output_id}", times=None, status=400)
        h, _ = run_to_end(a, "main", panel_pid(a))
        rec = a.fetch(h)
        self.assertEqual(rec["status"], "ok")
        self.assertIsNone(rec["platform"]["credits"])
        self.assertEqual(rec["platform"]["outputs"], {})

    # #30: a POST whose reply is lost is adopted, never re-POSTed blind
    def test_lost_run_reply_is_adopted_not_reposted(self):
        t, a = make(self.mode, e2e_latency_polls=0)
        pid = panel_pid(a)
        a.start("main", pid, {})                       # one earlier run on the same scenario
        n0 = len(t.fake.e2e_runs)
        t.fake.lose_reply(self.run_op())
        h = a.start("main", pid, {})
        self.assertEqual(len(t.fake.e2e_runs), n0 + 1, "exactly one run was created")
        newest = max(t.fake.e2e_runs.values(), key=lambda r: r["seq"])["id"]
        self.assertEqual(a._parse(h)[2], newest, "the handle is the run the lost POST created")

    def test_a_reply_lost_before_the_run_exists_raises_transient(self):
        t, a = make(self.mode, e2e_latency_polls=0)
        pid = panel_pid(a)
        t.fake.inject("server_error", op=self.run_op(), times=1, status=502)
        n0 = len(t.fake.e2e_runs)
        with self.assertRaises(Transient):
            a.start("main", pid, {})
        self.assertEqual(len(t.fake.e2e_runs), n0)
        a.start("main", pid, {})
        self.assertEqual(len(t.fake.e2e_runs), n0 + 1)

    # D8: no publish while a run is live; cancel reads the state back
    def test_no_publish_while_a_run_is_live(self):
        t, a = make(self.mode, live_wait_polls=3)
        slot = a.make_slot("coach/live", "main")
        a.write_prompt(slot, good_paragraphs(a))
        a.seal(slot, "live")
        pid = panel_pid(a, slot)
        t.fake.hang_e2e()
        h = a.start(slot, pid, {})
        n_pub = self.publishes(t)
        with self.assertRaises(Refused) as cm:
            a.promote(slot)
        self.assertIn("live", str(cm.exception))
        self.assertIn("next:", str(cm.exception))
        self.assertEqual(self.publishes(t), n_pub, "nothing was published")
        res = a.cancel([h])
        self.assertEqual([r["canceled"] for r in res], [True])
        self.assertTrue(a.poll(slot, [h])[0]["terminal"])
        self.assertEqual(a.fetch(h)["status"], "env_error")
        a.promote(slot)

    def publishes(self, t):
        return sum(1 for m, p, _, _ in t.sent if m in ("POST", "PUT") and
                   (p.endswith("/publish") or p.endswith("/deployments") or p.endswith("/traffic-split")))

    def test_cancel_reads_state_back_after_a_502(self):
        t, a = make(self.mode)
        pid = panel_pid(a)
        t.fake.hang_e2e(times=2)
        h1, h2 = a.start("main", pid, {}), a.start("main", pid, {})
        a.poll("main", [h1, h2])
        t.fake.lose_reply("POST /runs/{run_id}/cancel")           # cancelled, but the reply is a 502
        r1 = a.cancel([h1])[0]
        self.assertEqual((r1["canceled"], r1["state"]), (True, "canceled"), r1)
        t.fake.inject("server_error", op="POST /runs/{run_id}/cancel", times=1, status=502)  # 502, nothing done
        r2 = a.cancel([h2])[0]
        self.assertFalse(r2["canceled"], r2)
        self.assertEqual(r2["state"], "running")
        self.assertFalse(a.poll("main", [h2])[0]["terminal"])

    def test_cancel_body_and_path_are_vendored(self):
        t, a = make(self.mode)
        t.fake.hang_e2e()
        h = a.start("main", panel_pid(a), {})
        a.cancel([h])
        bad = [(m, p) for m, p, _, body in t.sent if subset.op_key(m, p) is None
               or subset.body_errors(subset.op_key(m, p), body)]
        self.assertEqual(bad, [])

    # #24: the probe checks variables in one E2E and sets sourceRunId when they are blank
    def test_probe_sets_source_run_id_when_variables_are_blank(self):
        t, a = make(self.mode, blank_vars_without_source=True, e2e_latency_polls=0)
        slot = a.make_slot("probe-scratch", "main")
        out = probe.e2e_probe(a, slot)
        v = out["variables"]
        self.assertTrue(v["blank_before"], v)
        self.assertFalse(v["blank_after"], v)
        self.assertEqual(a.source_run_id, v["source_run_id"])
        prod = {r["id"] for r in t.fake.runs.values() if not r["is_e2e_test"]}
        self.assertIn(v["source_run_id"], prod)
        self.assertIn("HAPPYROBOT_SOURCE_RUN_ID=" + v["source_run_id"], out["next"])
        later = a.ensure_panel(slot, [world("fr-tr-09")], [8], {"mode": "all"})["fr-tr-09@8"]
        body = a._bodies[later]
        self.assertEqual(body["sourceRunId"], v["source_run_id"])
        self.assertEqual(subset.body_errors(subset.op_key("POST", self.create_path(a, slot)), body), [])

    def create_path(self, a, slot):
        return f"/branches/{a._slot(slot)}/e2e-scenarios" if self.mode == "branches" else "/e2e-scenarios/"

    def test_probe_keeps_variables_that_render(self):
        t, a = make(self.mode, e2e_latency_polls=0)
        out = probe.e2e_probe(a, a.make_slot("probe-scratch", "main"))
        self.assertFalse(out["variables"]["blank_before"], out)
        self.assertIsNone(a.source_run_id)

    def test_source_run_id_env_var_reaches_every_scenario(self):
        t = FakeTransport(mode=self.mode)
        rid = next(r["id"] for r in t.fake.runs.values() if not r["is_e2e_test"])
        with mock.patch.dict(os.environ, {"HAPPYROBOT_SOURCE_RUN_ID": rid}):
            a = detect(t, sleep=lambda s: None, poll_interval=0.0)
        pid = panel_pid(a)
        self.assertEqual(a._bodies[pid]["sourceRunId"], rid)

    # #2: the probe runs one losing call and checks that it comes back as an outcome
    def test_probe_losing_call_is_an_outcome(self):
        t, a = make(self.mode, conversation=conv("failed"), e2e_latency_polls=0)
        out = probe.e2e_probe(a, a.make_slot("probe-scratch", "main"))
        lc = out["losing_call"]
        self.assertTrue(lc["ok"], lc)
        self.assertEqual((lc["status"], lc["result_state"]), ("ok", "failed"))
        self.assertTrue(out["ok"])

    def test_probe_flags_a_losing_call_that_carries_an_error_code(self):
        t, a = make(self.mode, conversation=conv(raise_=True), e2e_latency_polls=0)
        out = probe.e2e_probe(a, a.make_slot("probe-scratch", "main"))
        self.assertFalse(out["losing_call"]["ok"])
        self.assertFalse(out["ok"])
        self.assertIn("next:", out["next"])

    # #28: northstars are generated once, then recreated on every fork
    def test_northstars_generated_once_then_recreated(self):
        t = FakeTransport(mode=self.mode)
        main = t.fake._main_container()
        t.fake.ns_store[(main, t.fake.prompt_pid)] = []            # the workflow ships no northstars
        gen, lst, lag = t.fake.x_ns_generate, t.fake.x_ns_list, {"n": 0}

        def generate(pp, q, b):
            lag["n"] = 2                                           # generation is asynchronous
            return gen(pp, q, b)

        def listing(pp, q, b):
            if lag["n"] > 0:
                lag["n"] -= 1
                return 200, {"data": [], "suggestions": [], "folders": [], "generation_status": "running"}
            return lst(pp, q, b)
        t.fake.x_ns_generate, t.fake.x_ns_list = generate, listing
        a = detect(t, sleep=lambda s: None, poll_interval=0.0)
        s1, s2 = a.make_slot("coach/ns-a", "main"), a.make_slot("coach/ns-b", "main")
        self.assertEqual(sum(1 for m, p, _, _ in t.sent if p.endswith("/generate")), 1)
        names = [sorted(n["name"] for n in a._northstars(s) if n.get("enabled", True)) for s in (s1, s2)]
        self.assertEqual(names[0], names[1])
        self.assertTrue(names[0])
        for s in (s1, s2):
            h, st = run_to_end(a, s, panel_pid(a, s))
            self.assertTrue(st["terminal"] and not st["error"], st)

    # #34: deployment checks may take longer than 4 minutes
    def test_long_deployment_checks_are_waited_for(self):
        if self.mode != "branches":
            self.skipTest("checks are a branches-mode deploy")
        t, a = make(self.mode, deployment_checks=("pass", 200))
        slot = a.make_slot("coach/slow", "main")
        a.write_prompt(slot, good_paragraphs(a))
        a.seal(slot, "slow checks")
        p = a.promote(slot)
        self.assertEqual(a.production()["main_id"], p["id"])

    # D8: a publish or deploy whose reply is lost is read back, never repeated
    def test_lost_publish_reply_is_read_back(self):
        t, a = make(self.mode)
        slot = a.make_slot("coach/lost", "main")
        a.write_prompt(slot, good_paragraphs(a))
        a.seal(slot, "lost reply")
        before = a.production()["main_id"]
        op = ("POST /workflows/{workflow_id}/deployment-targets/{target_id}/deployments" if self.mode == "branches"
              else "POST /versions/{version_id}/publish")
        t.fake.lose_reply(op)
        p = a.promote(slot)
        self.assertEqual(a.production()["main_id"], p["id"])
        self.assertEqual(p["previous_id"], before)
        t.fake.lose_reply("PUT /workflows/{workflow_id}/deployment-targets/{target_id}/traffic-split"
                          if self.mode == "branches" else "POST /versions/{version_id}/publish")
        self.assertEqual(a.rollback(p)["main_id"], before)


class TestBranchesFixes(Modes, unittest.TestCase):
    mode = "branches"


class TestVersionsFixes(Modes, unittest.TestCase):
    mode = "versions"


class TestDetectFixes(unittest.TestCase):
    # #21: the workflow comes from HAPPYROBOT_WORKFLOW_ID; a key that sees several never guesses
    def test_workflow_id_env_var(self):
        t = FakeTransport(mode="branches")
        with mock.patch.dict(os.environ, {"HAPPYROBOT_WORKFLOW_ID": t.fake.wf["id"]}):
            a = detect(t, sleep=lambda s: None)
            self.assertEqual(a.describe()["workflow_id"], t.fake.wf["id"])
        self.assertFalse(any(p.rstrip("/") == "/workflows" for m, p, _, _ in t.sent), "never listed")

    def test_several_workflows_without_an_id_are_refused(self):
        t = FakeTransport(mode="branches")
        orig = t.fake.h_list_workflows

        def two(pp, q, b):
            s, js = orig(pp, q, b)
            js["data"] = list(js["data"]) + [dict(js["data"][0], id=str(uuid.uuid4()), name="Other")]
            return s, js
        t.fake.h_list_workflows = two
        with mock.patch.dict(os.environ, {"HAPPYROBOT_WORKFLOW_ID": ""}):
            with self.assertRaises(Refused) as cm:
                detect(t, sleep=lambda s: None)
        self.assertIn("HAPPYROBOT_WORKFLOW_ID", str(cm.exception))

    # #25: an unreadable branches listing means versions, except an auth refusal
    def test_refused_branches_listing_falls_back_to_versions(self):
        t = FakeTransport(mode="versions")
        t.fake.inject("server_error", op="GET /workflows/{workflow_id}/branches", times=1, status=400)
        self.assertIsInstance(detect(t, sleep=lambda s: None), VersionsAdapter)

    def test_auth_refusal_on_branches_listing_aborts(self):
        t = FakeTransport(mode="versions")
        t.fake.inject("server_error", op="GET /workflows/{workflow_id}/branches", times=1, status=403)
        with self.assertRaises(Refused):
            detect(t, sleep=lambda s: None)

    # #32: only an error about the agent-node field triggers the parent fallback
    def test_other_target_errors_are_not_the_agent_node_fallback(self):
        t, a = make("branches")
        orig, n = t.fake.h_create_scenario, []

        def once(pp, q, b):
            if not n:
                n.append(1)
                raise ApiError(400, "targetEnvironment must be one of development, production", "invalid_request")
            return orig(pp, q, b)
        t.fake.h_create_scenario = once
        with self.assertRaises(Refused):
            a.ensure_panel("main", [world()], [8], {"mode": "all"})


class TestRestTimeouts(unittest.TestCase):
    # #33: publish-class writes get the slow timeout, everything else the default
    def test_publish_class_requests_get_the_slow_timeout(self):
        seen = []

        class R:
            status, headers = 200, {}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"{}"

        def urlopen(req, timeout):
            seen.append((req.get_method(), req.full_url.rsplit("/api/v2", 1)[1], timeout))
            return R()
        with mock.patch.dict(os.environ, {"HAPPYROBOT_API_KEY": "sk_test_x"}), \
                mock.patch("urllib.request.urlopen", urlopen):
            t = RestTransport("http://127.0.0.1:1/api/v2")
            for m, p in (("GET", "/workflows/"), ("POST", "/versions/v1/publish"),
                         ("POST", "/workflows/w/deployment-targets/t/deployments"),
                         ("PUT", "/workflows/w/deployment-targets/t/traffic-split"), ("POST", "/runs/r/cancel")):
                t.request(m, p, body={} if m != "GET" else None)
        got = {p: to for _, p, to in seen}
        self.assertEqual(got["/workflows/"], 30.0)
        for p in ("/versions/v1/publish", "/workflows/w/deployment-targets/t/deployments",
                  "/workflows/w/deployment-targets/t/traffic-split"):
            self.assertEqual(got[p], 180.0, p)


if __name__ == "__main__":
    unittest.main()
