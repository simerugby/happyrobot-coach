"""Version workspace, runs/sessions/messages, pagination, faults, schema self-check, HTTP wrapper."""
import json
import pathlib
import sys
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fake_hr import FakeHappyRobot, spec  # noqa: E402
from fake_hr.server import make_server  # noqa: E402
from test_branches import GOOD, Base, BranchBase  # noqa: E402


class TestVersions(Base):
    mode = "versions"

    def live(self):
        return next(v for v in self.call("GET", f"/workflows/{self.wid}/versions")["data"] if v["is_live"])

    def prompt_node(self, vid):
        return next(n for n in self.call("GET", f"/versions/{vid}/nodes")["data"] if n["type"] == "prompt")

    def test_detection_signals(self):
        wf = self.call("GET", f"/workflows/{self.wid}")
        self.assertNotIn("deployment_targets", wf)
        self.assertEqual(wf["latest_version"]["id"], self.live()["id"])
        br = self.call("GET", f"/workflows/{self.wid}/branches")
        self.assertIsNone(br[0]["head_commit"])
        self.assertError(self.call("GET", f"/branches/{br[0]['id']}", expect=409), 409)

    def test_get_version_and_locked_edit(self):
        v = self.live()
        self.assertEqual(self.call("GET", f"/versions/{v['id']}/")["node_count"], 2)
        n = self.prompt_node(v["id"])
        self.assertError(self.call("PUT", f"/versions/{v['id']}/nodes/{n['id']}",
                                   {"type": "prompt", "prompt_md": "x"}, expect=409), 409)

    def test_fork_edit_publish_rollback(self):
        v1 = self.live()
        v2 = self.call("POST", f"/versions/{v1['id']}/fork", {}, expect=201)
        self.assertEqual((v2["version_number"], v2["is_published"]), (2, False))
        n = self.prompt_node(v2["id"])
        self.assertEqual(n["persistent_id"], self.prompt_node(v1["id"])["persistent_id"])
        self.call("PUT", f"/versions/{v2['id']}/nodes/{n['id']}", {"type": "agent", "name": "x"}, expect=400)
        out = self.call("PUT", f"/versions/{v2['id']}/nodes/{n['id']}",
                        {"type": "prompt", "prompt_md": GOOD % self.f.trigger_pid})
        self.assertIn("ROI", out["data"]["prompt_md"])
        self.assertError(self.call("POST", f"/versions/{v2['id']}/publish", {}, expect=409), 409)
        bad = self.call("POST", f"/versions/{v2['id']}/publish", {"unpublish_version_id": v2["id"]}, expect=400)
        self.assertError(bad, 400)
        pub = self.call("POST", f"/versions/{v2['id']}/publish", {"unpublish_version_id": v1["id"]})
        self.assertTrue(pub["is_live"])
        self.assertEqual(self.live()["id"], v2["id"])
        self.assertEqual(self.f.simulate_call()["version_id"], v2["id"])
        self.call("POST", f"/versions/{v1['id']}/publish", {"force": True})  # roll back
        self.assertEqual(self.live()["id"], v1["id"])

    def test_lock_unlock(self):
        v1 = self.live()
        self.assertError(self.call("POST", f"/versions/{v1['id']}/unlock", {}, expect=400), 400)  # 409 undeclared
        v2 = self.call("POST", f"/versions/{v1['id']}/fork", {}, expect=201)
        self.call("POST", f"/versions/{v2['id']}/lock", {})
        n = self.prompt_node(v2["id"])
        self.call("PUT", f"/versions/{v2['id']}/nodes/{n['id']}", {"type": "prompt", "prompt_md": "x"}, expect=409)
        self.call("POST", f"/versions/{v2['id']}/unlock", {})
        self.call("PUT", f"/versions/{v2['id']}/nodes/{n['id']}", {"type": "prompt", "prompt_md": "x"})

    def test_engine_v2_refusal(self):
        f = FakeHappyRobot(mode="versions", engine="v2", strict=True)
        wid = f.request("GET", "/workflows/").json["data"][0]["id"]
        v1 = f.request("GET", f"/workflows/{wid}/versions").json["data"][0]
        v2 = f.request("POST", f"/versions/{v1['id']}/fork", {}).json
        self.assertTrue(v2["warnings"])
        r = f.request("POST", f"/versions/{v2['id']}/publish", {"force": True})
        self.assertEqual(r.status, 400)
        self.assertIn("engine v2", r.json["message"])  # this 400 schema has no `details`
        self.assertEqual(v1["workflow_version"], 2)  # engine is detectable before publishing
        self.assertEqual(self.live()["workflow_version"], 3)

    def test_latest_version_is_newest_not_live(self):
        v1 = self.live()
        v2 = self.call("POST", f"/versions/{v1['id']}/fork", {}, expect=201)
        wf = self.call("GET", f"/workflows/{self.wid}")
        self.assertEqual((wf["latest_version"]["id"], wf["live_version"]["id"]), (v2["id"], v1["id"]))

    def test_max_adversary_messages_caps_user_turns(self):
        from fake_hr.buyers import scripted_buyer
        import random
        agent = {"prompt_md": "x", "initial_message": "hi"}
        for cap in (1, 2, 3, 20):
            out = scripted_buyer(agent, {"adversarial_prompt": "too expensive, competitor, busy",
                                         "max_adversary_messages": cap, "northstars": []}, random.Random(0))
            self.assertLessEqual(sum(m["role"] == "user" for m in out["messages"]), cap)

    def test_version_e2e_and_adversarial_messages(self):
        v = self.live()
        n = self.prompt_node(v["id"])
        s = self.call("POST", "/e2e-scenarios/", {
            "targetUseCaseId": self.wid, "targetAgentNodePersistentId": n["persistent_id"], "mode": "agent_isolated",
            "seeds": [], "targetEnvironment": "production", "name": "skeptic", "adversarialPrompt": "skeptic"},
            expect=201)["scenario"]
        rid = self.call("POST", f"/e2e-scenarios/{s['id']}/run", {"versionId": v["id"]}, expect=202)["scenarioRunId"]
        self.call("POST", f"/e2e-scenarios/{s['id']}/run", {}, expect=400)
        self.f.e2e_latency_polls = 0
        row = self.call("GET", f"/e2e-scenarios/{s['id']}/runs")["runs"][0]
        self.assertEqual((row["id"], row["target_version_id"]), (rid, v["id"]))
        msgs = self.call("GET", f"/adversarial-tests/runs/{rid}/messages")["messages"]
        self.assertEqual(msgs[0]["type"], "new_message")
        self.assertEqual(self.call("GET", f"/adversarial-tests/runs/{row['target_run_id']}/messages"), {"messages": msgs})

    def test_branch_only_routes_refused(self):
        self.call("GET", f"/workflows/{self.wid}/deployment-targets", expect=409)


class TestBranchModeRefusesVersionRoutes(BranchBase):
    def test_versions_only(self):
        self.assertError(self.call("GET", f"/workflows/{self.wid}/versions", expect=409), 409)


class TestRuns(BranchBase):
    def test_runs_camel_pagination_and_filters(self):
        r = self.call("GET", f"/workflows/{self.wid}/runs", query={"page_size": 5, "page": 2, "status": "completed"})
        self.assertEqual(r["pagination"], {"page": 2, "pageSize": 5, "totalPages": 3, "totalRecords": 12,
                                           "hasNextPage": True, "hasPreviousPage": True})
        self.call("GET", f"/workflows/{self.wid}/runs", query={"status": "succeeded"}, expect=400)
        dep = r["data"][0]["deployment_id"]
        n = len(self.call("GET", f"/workflows/{self.wid}/runs", query={"source": f"deployment:{dep}"})["data"])
        self.assertGreater(n, 0)
        self.assertEqual(self.call("GET", f"/workflows/{self.wid}/runs", query={"is_e2e_test": "true"})["data"], [])

    def test_run_detail_chain(self):
        rid = self.call("GET", f"/workflows/{self.wid}/runs")["data"][0]["id"]
        self.assertEqual(self.call("GET", f"/runs/{rid}")["status"], "completed")
        sess = self.call("GET", f"/runs/{rid}/sessions", query={"page_size": 1})
        self.assertIn("total_records", sess["pagination"])
        msgs = self.call("GET", f"/sessions/{sess['data'][0]['id']}/messages", query={"page_size": 2})
        self.assertEqual([m["turn_index"] for m in msgs["data"]], [0, 1])
        self.assertTrue(msgs["pagination"]["has_next_page"])
        nodes = self.call("GET", f"/runs/{rid}/nodes")["data"]
        out = self.call("GET", f"/runs/{rid}/outputs/{nodes[-1]['output_id']}")["data"]
        self.assertIn(out["data"]["outcome"], ("sale", "no_sale"))
        self.assertEqual(len(self.call("GET", f"/runs/{rid}/audits")["data"]), 3)
        self.call("GET", f"/runs/{rid}/outputs/{rid}", expect=404)

    def test_mark_creates_flag_and_trigger(self):
        rid = self.call("GET", f"/workflows/{self.wid}/runs")["data"][0]["id"]
        out = self.call("POST", f"/runs/{rid}/mark", {"annotation": "incorrect", "correction": "pitched past price"})
        self.assertIn("issue_id", out)
        flags = self.call("GET", f"/runs/{rid}/flags")["data"]
        self.assertEqual(flags[0]["id"], out["issue_id"])
        self.assertEqual(len(self.call("GET", f"/workflows/{self.wid}/runs", query={"annotation": "incorrect"})["data"]), 1)
        t = self.call("POST", f"/workflows/{self.wid}/runs", {"payload": {"persona": "busy, call later"},
                                                             "environment": "production"})
        self.assertEqual(self.call("GET", f"/runs/{t['run_id']}")["id"], t["run_id"])


class TestFaults(BranchBase):
    def test_rate_limit_with_retry_after(self):
        self.f.inject("rate_limit", op="GET /workflows/{workflow_id}/runs", times=2, retry_after=3)
        for _ in range(2):
            r = self.f.request("GET", f"/workflows/{self.wid}/runs")
            self.assertEqual((r.status, r.headers["Retry-After"], r.json["details"]["retry_after"]), (429, "3", 3))
        self.assertEqual(self.f.request("GET", f"/workflows/{self.wid}/runs").status, 200)

    def test_server_errors(self):
        self.f.inject("server_error", op="*", times=1)
        self.f.inject("server_error", op="*", times=1, status=503)
        self.assertEqual(self.f.request("GET", "/api-key/describe").status, 500)
        self.assertEqual(self.f.request("GET", "/api-key/describe").status, 503)
        self.assertEqual(self.f.request("GET", "/api-key/describe").status, 200)

    def test_latency(self):
        self.f.inject("latency", op="GET /api-key/describe", times=None, latency=2.5)
        self.call("GET", "/api-key/describe")
        self.call("GET", "/api-key/describe")
        self.assertEqual(self.slept, [2.5, 2.5])

    def test_forced_conflict(self):
        self.f.inject("conflict")
        body = self.edit("x", expect=409)
        self.assertIn("node_conflict", body)
        self.edit("x")  # retry with the same counters succeeds

    def test_publish_refusal_on_v3(self):
        f = FakeHappyRobot(mode="versions", strict=True)
        f.inject("publish_refusal")
        vid = f.request("GET", f"/workflows/{f.wf['id']}/versions").json["data"][0]["id"]
        self.assertEqual(f.request("GET", f"/versions/{vid}/").status, 200)  # only publish is hit
        self.assertEqual(f.request("POST", f"/versions/{vid}/publish", {"force": True}).status, 400)

    def test_chaos_is_seeded(self):
        def statuses():
            f = FakeHappyRobot(seed_runs=0)
            f.chaos(0.5, seed=7)
            return [f.request("GET", "/api-key/describe").status for _ in range(20)]
        a = statuses()
        self.assertEqual(a, statuses())
        self.assertTrue({429, 500} & set(a) and 200 in a)


class TestSchemaSelfCheck(unittest.TestCase):
    def test_validator_catches_seeded_defects(self):
        s = spec.response_schema("GET /branches/{branch_id}/e2e-scenarios/{scenario_persistent_id}/runs", 200)
        f = FakeHappyRobot(seed_runs=0)
        good = f._fit("GET /branches/{branch_id}/e2e-scenarios/{scenario_persistent_id}/runs", 200, {"runs": []})
        self.assertEqual(spec.validate(good, s), [])
        self.assertTrue(spec.validate({"runs": [{"result_state": "bogus"}]}, s))
        self.assertTrue(spec.validate({"runs": [], "extra": 1}, s))
        self.assertTrue(spec.validate({}, s))

    def test_every_route_is_in_the_vendored_spec(self):
        from fake_hr.fake import ROUTE_KEYS
        self.assertEqual([k for k in ROUTE_KEYS if k not in spec.ops()], [])


class TestHttpServer(unittest.TestCase):
    def test_round_trip(self):
        fake = FakeHappyRobot(strict=True, seed_runs=2)
        srv = make_server(fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            def req(method, path, body=None, auth=True):
                r = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
                                           headers={"Content-Type": "application/json"} |
                                           ({"Authorization": "Bearer sk_test_x"} if auth else {}))
                try:
                    with urllib.request.urlopen(r, timeout=5) as resp:
                        return resp.status, json.loads(resp.read()), resp.headers
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read()), e.headers
            st, body, _ = req("GET", "/api/v2/workflows/")
            self.assertEqual((st, len(body["data"])), (200, 1))
            self.assertEqual(req("GET", "/api/v2/workflows/", auth=False)[0], 401)
            self.assertEqual(req("POST", "/__fake__/faults", {"kind": "rate_limit", "retry_after": 4})[0], 200)
            st, body, h = req("GET", "/api/v2/api-key/describe")
            self.assertEqual((st, h["Retry-After"]), (429, "4"))
            self.assertEqual(len(req("POST", "/__fake__/traffic", {"n": 2})[1]["run_ids"]), 2)
            self.assertEqual(req("GET", "/__fake__/log")[1]["schema_violations"], [])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
