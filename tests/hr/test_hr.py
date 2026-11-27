"""L1 hr: the full adapter loop in both modes on FakeTransport, request-body fidelity against
vendor/coach-subset.json, and one named test per R20 trap. Each trap test runs the scenario twice:
handler on (must pass) and handler disabled (must go red), so disabling a handler fails the suite."""
import copy
import unittest

from coach import contracts
from coach.contracts import Conflict, Mismatch, RateLimited, Refused
from coach.hr import HANDLERS, BranchesAdapter, FakeTransport, VersionsAdapter, detect, subset

GOOD = [{"type": "paragraph", "children": [{"text": "You are a sales agent for FreightCo calling "},
                                           {"type": "variable", "children": [{"text": ""}],
                                            "group_id": "GROUP", "variable_id": "company_name"},
                                           {"text": "."}]},
        {"type": "paragraph", "children": [{"text": "Ask questions first, then explain the value and ROI."}]},
        {"type": "paragraph", "children": [{"text": "Always propose a next step and book a meeting."}]}]


def world(wid="fr-tr-01", persona="A logistics manager on a tight budget. Thinks your price is too expensive."):
    w = contracts.example("World")
    w.update(world_id=wid, persona=persona, opening="Hello, who is this?")
    return w


def make(mode="branches", disable=(), page_size=100, **fake_kw):
    t = FakeTransport(mode=mode, **fake_kw)
    slept = []
    a = detect(t, sleep=slept.append, disable=disable, page_size=page_size, poll_interval=0.0)
    a.slept = slept
    return t, a


def good_paragraphs(a):
    """GOOD with the variable chip pointed at the workflow's real trigger group."""
    p = copy.deepcopy(GOOD)
    chips = [c for par in a.read_agent("main")["paragraphs"] for c in par["children"] if c.get("type") == "variable"]
    p[0]["children"][1]["group_id"] = chips[0]["group_id"]
    return p


def scenario_of(t, slot, pid):
    return t.fake.scenarios.get((slot, pid)) or t.fake.scenarios[(None, pid)]


def run_to_end(a, slot, pid, polls=10, inputs=None, adversary_model=None):
    h = a.start(slot, pid, inputs or {}, adversary_model)
    for _ in range(polls):
        st = a.poll(slot, [h])[0]
        if st["terminal"]:
            return h, st
    return h, st


class Loop:
    mode = "branches"

    def test_full_loop(self):
        self.loop()

    def loop(self):
        t, a = make(self.mode)
        d = a.describe()
        self.assertEqual(d["mode"], self.mode)
        for k in ("mode", "engine", "cluster", "workflow_id", "prompt_pid", "agent_pid", "northstars", "tools",
                  "outputs", "spec_hash"):
            self.assertIn(k, d)
        main = a.read_agent("main")
        contracts.validate("Snapshot", main)
        slot = a.make_slot("coach/iter-01", "main")
        self.assertEqual(a.make_slot("coach/iter-01", "main"), slot, "make_slot is idempotent by name")
        paras = good_paragraphs(a)
        snap = a.write_prompt(slot, paras, initial_message="Hi, this is Alex from FreightCo.")
        contracts.validate("Snapshot", snap)
        self.assertEqual(subset.plate_md(snap["paragraphs"]), subset.plate_md(paras))
        self.assertEqual(a.read_agent(slot)["prompt_hash"], snap["prompt_hash"])
        self.assertNotEqual(snap["prompt_hash"], main["prompt_hash"])
        sealed = a.seal(slot, "coach: ask questions, propose a next step")
        self.assertIsInstance(sealed, str)
        panel = a.ensure_panel(slot, [world(), world("fr-tr-02", "Happy with the current supplier.")], [8, 20],
                               {"mode": "all"})
        self.assertEqual(sorted(panel), ["fr-tr-01@20", "fr-tr-01@8", "fr-tr-02@20", "fr-tr-02@8"])
        self.assertEqual(a.ensure_panel(slot, [world()], [8, 20], {"mode": "all"}),
                         {k: v for k, v in panel.items() if k.startswith("fr-tr-01")}, "panel idempotent by name")
        h, st = run_to_end(a, slot, panel["fr-tr-01@20"])
        self.assertTrue(st["terminal"], st)
        self.assertIn(st["result_state"], ("passed", "audit_failed", "inconclusive"))
        rec = a.fetch(h)
        contracts.validate("RunRecord", rec)
        self.assertGreaterEqual(len(rec["turns"]), 2)
        self.assertTrue(all(tu.get("message_id") for tu in rec["turns"]))
        self.assertIn("outcome", rec["platform"]["outputs"])
        self.assertGreater(rec["platform"]["credits"], 0, "credits come from /billing/usage/runs/{run_id}")
        # the adversary-model variant: PlatformSim passes req["adversary_model"] on every start
        hm, stm = run_to_end(a, slot, panel["fr-tr-02@8"], adversary_model="claude-haiku-5-5")
        self.assertTrue(stm["terminal"], stm)
        vpid = a._parse(hm)[1]
        self.assertNotEqual(vpid, panel["fr-tr-02@8"])
        vs = scenario_of(t, slot, vpid)
        self.assertEqual((vs["adversarial_model"], vs["max_adversary_messages"]), ("claude-haiku-5-5", 8))
        self.assertEqual(a._parse(a.start(slot, panel["fr-tr-02@8"], {}, adversary_model="claude-haiku-5-5"))[1],
                         vpid, "the variant scenario is made once per (slot, model)")
        case = a.extract_case(h, rec["turns"][-1]["message_id"])
        res = a.run_case(slot, case, 3)
        self.assertEqual(len(res), 3)
        for r in res:
            self.assertEqual(set(r), {"passed", "output_messages", "judge_reasoning"})
        before = a.production()
        prom = a.promote(slot)
        self.assertIn(prom["kind"], ("deploy", "publish"))
        self.assertEqual(prom["previous_id"], before["main_id"])
        after = a.production()
        self.assertEqual(after["main_id"], prom["id"])
        self.assertEqual(after["prompt_hash"], snap["prompt_hash"])
        back = a.rollback(prom)
        self.assertEqual(back["main_id"], before["main_id"])
        self.assertEqual(a.production()["prompt_hash"], before["prompt_hash"])
        return t

    def test_every_request_body_matches_the_vendored_subset(self):
        t = self.loop()
        self.assertGreater(len(t.sent), 20)
        bad = []
        for method, path, params, body in t.sent:
            key = subset.op_key(method, path)
            self.assertIsNotNone(key, f"{method} {path} is not a vendored operation")
            bad += [(key, e) for e in subset.body_errors(key, body)]
        self.assertEqual(bad, [])

    def test_unsealed_slot_is_never_promoted(self):
        t, a = make(self.mode)
        slot = a.make_slot("coach/dirty", "main")
        a.write_prompt(slot, good_paragraphs(a))
        with self.assertRaises(Refused):
            a.promote(slot)

    def test_poll_accepts_main_and_slot_names(self):
        """Arms carry slot "main" (and loop code may pass a name): poll resolves it like start does."""
        t, a = make(self.mode, e2e_latency_polls=0)
        pid = a.ensure_panel("main", [world()], [8], {"mode": "all"})["fr-tr-01@8"]
        h = a.start("main", pid, {})
        st = a.poll("main", [h])[0]
        self.assertTrue(st["terminal"] and st["target_run_id"], st)
        slot = a.make_slot("coach/named", "main")
        pid2 = a.ensure_panel("coach/named", [world()], [8], {"mode": "all"})["fr-tr-01@8"]
        h2 = a.start("coach/named", pid2, {})
        self.assertTrue(a.poll("coach/named", [h2])[0]["target_run_id"])
        self.assertEqual(a.poll(slot, [h])[0]["error"], "handle is not on this slot")

    def test_read_back_mismatch_raises(self):
        t, a = make(self.mode)
        slot = a.make_slot("coach/mm", "main")
        if self.mode == "branches":
            orig = t.fake._apply_prompt_update
            t.fake._apply_prompt_update = lambda node, up: orig(node, dict(up, prompt=up["prompt"][:-1]))
        else:
            orig = t.fake.h_put_version_node
            t.fake.h_put_version_node = lambda pp, q, b: orig(pp, q, dict(b, prompt_md=b["prompt_md"] + " (edited)"))
        with self.assertRaises(Mismatch):
            a.write_prompt(slot, good_paragraphs(a))

    def test_compile_fn_ids_are_the_adapters(self):
        """L3's compile_scenario knows neither the agent node nor slot-local northstar ids."""
        t = FakeTransport(mode=self.mode)

        def compile_fn(w, cap, grading):
            return {"name": "x", "mode": "agent_isolated", "seeds": [], "targetEnvironment": "development",
                    "targetAgentNodePersistentId": "00000000-0000-0000-0000-000000000000",
                    "adversarialPrompt": "p", "maxAdversaryMessages": cap, "respectBusinessHours": False,
                    "gradingScope": grading}
        a = detect(t, sleep=lambda s: None, compile_fn=compile_fn, poll_interval=0.0)
        slot = a.make_slot("coach/cf", "main")
        names = [n["name"] for n in t.fake.northstars][:1]
        pid = a.ensure_panel(slot, [world()], [8], names)["fr-tr-01@8"]
        s = scenario_of(t, slot, pid)
        self.assertEqual(s["target_agent_node_persistent_id"], a.describe()["prompt_pid"])
        self.assertEqual(s["grading_scope"]["mode"], "selected")
        self.assertEqual(len(s["grading_scope"]["northstar_persistent_ids"]), 1)

    def test_experiment_active_is_read(self):
        t, a = make(self.mode)
        self.assertFalse(a.production()["experiment_active"])
        t.fake.experiments.append({"status": "active", "environment": "production"})
        self.assertTrue(a.production()["experiment_active"])


class TestBranchesLoop(Loop, unittest.TestCase):
    mode = "branches"


class TestVersionsLoop(Loop, unittest.TestCase):
    mode = "versions"


class TestDetect(unittest.TestCase):
    def test_detect_picks_the_workspace(self):
        self.assertIsInstance(detect(FakeTransport(mode="branches")), BranchesAdapter)
        self.assertIsInstance(detect(FakeTransport(mode="versions")), VersionsAdapter)

    def test_handlers_are_the_eleven_r20_traps(self):
        self.assertEqual(len(HANDLERS), 11)


class Traps(unittest.TestCase):
    """One named test per R20 trap; `check(disable)` returns normally when handled and raises when not."""

    def both(self, name, check):
        check(())
        with self.assertRaises(Exception, msg=f"disabling {name} must turn this test red"):
            check((name,))

    # 1 ---------------------------------------------------------------- 409
    def test_trap_409_refresh_once(self):
        def check(disable):
            t, a = make(disable=disable)
            slot = a.make_slot("coach/c409", "main")
            t.fake.inject("conflict", times=1)
            snap = a.write_prompt(slot, good_paragraphs(a))
            assert subset.plate_md(snap["paragraphs"]) == subset.plate_md(good_paragraphs(a))
        self.both("conflict_409", check)

    def test_trap_409_stale_counters_are_refreshed(self):
        """A real concurrent edit lands between the adapter's read and its write: the retry must carry
        the refreshed counter, not resend the stale one."""
        def check(disable):
            t, a = make(disable=disable)
            slot = a.make_slot("coach/stale", "main")
            pid = a.describe()["prompt_pid"]
            inner, bumped = t.request, []

            def request(method, path, params=None, body=None):
                if method == "POST" and path.endswith("/operations") and not bumped:
                    bumped.append(1)
                    t.fake.branches[slot]["node_counters"][pid] += 1  # someone else's edit
                return inner(method, path, params, body)
            t.request = request
            snap = a.write_prompt(slot, good_paragraphs(a))
            assert subset.plate_md(snap["paragraphs"]) == subset.plate_md(good_paragraphs(a))
        self.both("conflict_409", check)

    def test_unresolved_409_stays_in_the_error_set(self):
        t, a = make(disable=("checks_in_progress",), deployment_checks=("pass", 3))
        slot = a.make_slot("coach/c409d", "main")
        a.seal(slot, "first")
        a.promote(slot)
        with self.assertRaises(Conflict):  # the target is still running checks
            a.promote(slot)

    def test_resumed_adapter_makes_a_valid_model_variant(self):
        """A fresh adapter (kill and resume) rebuilds the variant body from GET, sending no null fields."""
        t, a = make(e2e_latency_polls=0)
        slot = a.make_slot("coach/resume", "main")
        pid = a.ensure_panel(slot, [world()], [20], {"mode": "all"})["fr-tr-01@20"]
        b = detect(t, sleep=lambda s: None, poll_interval=0.0)
        n0 = len(t.sent)
        h = b.start(slot, pid, {}, adversary_model="claude-sonnet-5-5")
        self.assertTrue(b.poll(slot, [h])[0]["terminal"])
        bad = [(m, p, e) for m, p, _, body in t.sent[n0:] for e in subset.body_errors(subset.op_key(m, p), body)]
        self.assertEqual(bad, [])
        self.assertEqual(scenario_of(t, slot, b._parse(h)[1])["max_adversary_messages"], 20)

    def test_trap_409_twice_raises_conflict(self):
        t, a = make()
        slot = a.make_slot("coach/c409b", "main")
        t.fake.inject("conflict", times=2)
        with self.assertRaises(Conflict):
            a.write_prompt(slot, good_paragraphs(a))

    # 2 ------------------------------------------------------ 4 pagination shapes
    def test_trap_pagination_camel_runs(self):
        def check(disable):
            t, a = make(disable=disable, page_size=5)
            assert len(a.list_runs(status="completed")) == 12, "all 12 seeded runs across pages"
        self.both("pagination", check)

    def test_trap_pagination_snake_messages(self):
        def check(disable):
            t, a = make(disable=disable, page_size=3)
            slot = a.make_slot("coach/pg", "main")
            pid = a.ensure_panel(slot, [world()], [20], {"mode": "all"})["fr-tr-01@20"]
            h, _ = run_to_end(a, slot, pid)
            rec = a.fetch(h)
            run_id = rec["platform"]["target_run_id"]
            n = sum(len(s["messages"]) for s in t.fake.sessions.values() if s["run_id"] == run_id)
            assert n > 3 and len(rec["turns"]) == n, (n, len(rec["turns"]))
        self.both("pagination", check)

    def test_trap_pagination_cursor_commits(self):
        def check(disable):
            t, a = make(disable=disable, commit_page_size=2)
            slot = a.make_slot("coach/cur", "main")
            for i in range(4):
                a.seal(slot, f"c{i}")
            assert len(a.commits(slot)) == 5, "4 new commits + the initial one"
        self.both("pagination", check)

    def test_trap_pagination_limit_e2e_runs(self):
        def check(disable):
            t, a = make(disable=disable, e2e_latency_polls=0)
            slot = a.make_slot("coach/lim", "main")
            pid = a.ensure_panel(slot, [world()], [8], {"mode": "all"})["fr-tr-01@8"]
            first = a.start(slot, pid, {})
            for _ in range(24):
                a.start(slot, pid, {})
            st = a.poll(slot, [first])[0]
            assert st["terminal"] and st["target_run_id"], st
        self.both("pagination", check)

    # 3 ------------------------------------------------------------ list-and-match
    def test_trap_list_and_match(self):
        def check(disable):
            t, a = make(disable=disable, e2e_latency_polls=0)
            slot = a.make_slot("coach/lm", "main")
            pid = a.ensure_panel(slot, [world()], [8], {"mode": "all"})["fr-tr-01@8"]
            h1, h2 = a.start(slot, pid, {}), a.start(slot, pid, {})
            s1, s2 = a.poll(slot, [h1, h2])
            assert s1["target_run_id"] and s1["target_run_id"] != s2["target_run_id"], (s1, s2)
        self.both("list_and_match", check)

    # 4 ------------------------------------------------------------ northstar refusal
    def test_trap_northstar_refusal(self):
        def check(disable):
            t, a = make(disable=disable)
            slot = a.make_slot("coach/ns", "main")
            pid = a.ensure_panel(slot, [world()], [8], {"mode": "all"})["fr-tr-01@8"]
            h, st = run_to_end(a, slot, pid)
            assert st["terminal"], st
        self.both("northstars", check)

    def test_northstars_recreated_without_contradiction(self):
        t, a = make()
        slot = a.make_slot("coach/ns2", "main")
        names = sorted(n["name"] for n in t.fake.ns_store[(slot, a.describe()["prompt_pid"])])
        self.assertEqual(names, sorted(n["name"] for n in t.fake.northstars))

    # 5 ------------------------------------------------------- the 8-message default
    def test_trap_eight_message_default(self):
        def check(disable):
            t, a = make(disable=disable)
            slot = a.make_slot("coach/m8", "main")
            pid = a.ensure_panel(slot, [world()], [20], {"mode": "all"})["fr-tr-01@20"]
            s = t.fake.scenarios[(slot, pid)]
            assert s["max_adversary_messages"] == 20, s["max_adversary_messages"]
        self.both("max_messages", check)

    # 6 --------------------------------------------------------------- business hours
    def test_trap_business_hours(self):
        def check(disable):
            t, a = make(disable=disable)
            slot = a.make_slot("coach/bh", "main")
            pid = a.ensure_panel(slot, [world()], [8], {"mode": "all"})["fr-tr-01@8"]
            h, st = run_to_end(a, slot, pid, polls=6)
            assert st["terminal"], "a Saturday run that respects business hours never starts"
        self.both("business_hours", check)

    # 7 ------------------------------------------------------------- engine-v2 publish
    def test_trap_engine_v2_publish(self):
        def check(disable):
            t, a = make("versions", disable=disable, engine="v2")
            slot = a.make_slot("coach/v2", "main")
            a.write_prompt(slot, good_paragraphs(a))
            a.seal(slot, "v2 candidate")
            p = a.promote(slot)
            assert p["kind"] == "human_step" and p["id"] == slot, p
            assert a.production()["main_id"] == p["previous_id"]
        self.both("engine_v2", check)

    # 8 ----------------------------------------------------------- checks_in_progress
    def test_trap_checks_in_progress(self):
        def check(disable):
            t, a = make(disable=disable, deployment_checks=("pass", 3))
            slot = a.make_slot("coach/ck", "main")
            a.write_prompt(slot, good_paragraphs(a))
            a.seal(slot, "checked")
            p = a.promote(slot)
            assert a.production()["main_id"] == p["id"], "promote returns only once checks published it"
            a.rollback(p)
        self.both("checks_in_progress", check)

    def test_failed_checks_refuse_promotion(self):
        t, a = make(deployment_checks=("fail", 2))
        slot = a.make_slot("coach/ckf", "main")
        a.seal(slot, "will fail")
        with self.assertRaises(Refused):
            a.promote(slot)

    # 9 -------------------------------------------------------- requires_confirmation
    def test_trap_requires_confirmation(self):
        def check(disable):
            t, a = make(disable=disable)
            before = a.production()["main_id"]
            slot = a.make_slot("coach/rc", "main")
            a.write_prompt(slot, good_paragraphs(a))
            a.seal(slot, "rc")
            p = a.promote(slot)
            assert a.rollback(p)["main_id"] == before
            assert a.production()["main_id"] == before
        self.both("requires_confirmation", check)

    # 10 ------------------------------------------------------ fork drops working changes
    def test_trap_fork_drops_working_changes(self):
        def check(disable):
            t, a = make(disable=disable)
            base = a.make_slot("coach/base", "main")
            work = a.write_prompt(base, good_paragraphs(a))  # uncommitted on purpose
            child = a.make_slot("coach/child", base)
            assert a.read_agent(child)["prompt_hash"] == work["prompt_hash"]
        self.both("fork_working_changes", check)

    # 11 ------------------------------------------------------------- 429 Retry-After
    def test_trap_retry_after_429(self):
        def check(disable):
            t, a = make(disable=disable)
            t.fake.inject("rate_limit", times=2, retry_after=3)
            assert a.read_agent("main")["prompt_md"]
            assert a.slept[-2:] == [3.0, 3.0], a.slept
        self.both("retry_after", check)

    def test_persistent_429_raises_rate_limited(self):
        t, a = make()
        t.fake.inject("rate_limit", times=None, retry_after=2)
        with self.assertRaises(RateLimited) as cm:
            a.read_agent("main")
        self.assertEqual(cm.exception.retry_after, 2.0)


if __name__ == "__main__":
    unittest.main()
