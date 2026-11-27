"""Branch workspace: workflows, graph, fork, promptUpdated + 409, commits, E2E, deployments, rollback."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from fake_hr import FakeHappyRobot, md_to_plate, plate_to_md  # noqa: E402
from fake_hr import spec  # noqa: E402

GOOD = ("You are a sales agent for FreightCo calling {{%s.company_name}}.\n"
        "Ask questions first and listen to what their current supplier gets wrong.\n"
        "On price, explain the value and ROI.\n"
        "Always propose a next step and book a meeting.")


class Base(unittest.TestCase):
    mode = "branches"

    def setUp(self):
        self.f = FakeHappyRobot(mode=self.mode, strict=True, sleep=self._sleep)
        self.slept = []
        self.wid = self.f.request("GET", "/workflows/").json["data"][0]["id"]

    def _sleep(self, s):
        self.slept.append(s)

    def call(self, method, path, body=None, query=None, expect=200, headers=None):
        r = self.f.request(method, path, body=body, query=query, headers=headers)
        self.assertEqual(r.status, expect, r.json)
        return r.json

    def assertError(self, body, status):
        self.assertEqual(body["statusCode"], status)
        self.assertIsInstance(body["error"], str)
        self.assertEqual(spec.validate(body, {"type": "object", "required": ["error"]}), [])


class BranchBase(Base):
    def setUp(self):
        super().setUp()
        self.main = self.call("GET", f"/workflows/{self.wid}/branches")[0]
        self.fork = self.call("POST", f"/branches/{self.main['id']}/fork", {"name": "coach/iter-01"}, expect=201)
        g = self.call("GET", f"/branches/{self.fork['id']}")
        self.prompt = next(n for n in g["nodes"] if n["type"] == "prompt")
        self.counters = g["node_counters"]

    def edit(self, md, counter=None, expect=200):
        pid = self.prompt["persistent_id"]
        return self.call("POST", f"/branches/{self.fork['id']}/operations",
                         {"op": {"type": "promptUpdated", "nodeId": pid, "update": {"prompt_md": md}},
                          "expected_node_counters": {pid: self.counters[pid] if counter is None else counter}},
                         expect=expect)


class TestWorkflowAndGraph(BranchBase):
    def test_describe_and_auth(self):
        self.assertIn("orgId", self.call("GET", "/api-key/describe"))
        bad = self.call("GET", "/api-key/describe", headers={"Authorization": "Bearer nope"}, expect=401)
        self.assertError(bad, 401)

    def test_workflow_by_slug_and_targets(self):
        wf = self.call("GET", "/workflows/weak-sales-agent")
        self.assertEqual(wf["id"], self.wid)
        self.assertEqual({t["environment"] for t in wf["deployment_targets"]}, {"production", "development"})
        self.assertIsNone(wf["latest_version"])  # stale/null on branches
        self.assertError(self.call("GET", "/workflows/nope", expect=404), 404)

    def test_list_workflows_snake_pagination(self):
        pg = self.call("GET", "/workflows/", query={"page_size": 1})["pagination"]
        self.assertEqual(set(pg), {"page", "page_size", "total_pages", "total_records", "has_next_page",
                                   "has_previous_page"})

    def test_graph_prompt_node(self):
        self.assertTrue(self.prompt["prompt_md"].startswith("You are a sales agent"))
        self.assertEqual(plate_to_md(self.prompt["prompt"]), self.prompt["prompt_md"])
        var = [c for p in self.prompt["prompt"] for c in p["children"] if c.get("type") == "variable"]
        self.assertEqual(var[0]["variable_id"], "company_name")
        self.assertIn("{{%s.company_name}}" % var[0]["group_id"], self.prompt["prompt_md"])

    def test_branch_list_shows_fork(self):
        names = {b["name"]: b for b in self.call("GET", f"/workflows/{self.wid}/branches")}
        self.assertEqual(names["coach/iter-01"]["forked_from_branch_id"], self.main["id"])
        self.assertEqual(names["coach/iter-01"]["head_commit"], self.main["head_commit"])

    def test_fork_duplicate_name_409_and_bad_uuid_400(self):
        self.assertError(self.call("POST", f"/branches/{self.main['id']}/fork", {"name": "coach/iter-01"},
                                   expect=409), 409)
        self.assertError(self.call("GET", "/branches/not-a-uuid", expect=400), 400)

    def test_unknown_route_404(self):
        self.assertError(self.call("GET", "/nothing/here", expect=404), 404)


class TestOperations(BranchBase):
    def test_prompt_updated_moves_counters(self):
        pid = self.prompt["persistent_id"]
        out = self.edit("new prompt")
        self.assertTrue(out["success"])
        self.assertEqual(out["node_counters"][pid], self.counters[pid] + 1)
        self.assertEqual(out["graph_counter"], out["previous_graph_counter"] + 1)
        node = next(n for n in self.call("GET", f"/branches/{self.fork['id']}")["nodes"] if n["persistent_id"] == pid)
        self.assertEqual(node["prompt_md"], "new prompt")
        self.assertNotEqual(node["id"], self.prompt["id"])  # new revision after a commit

    def test_stale_counter_409_node_conflict(self):
        self.edit("first")
        body = self.edit("second", counter=self.counters[self.prompt["persistent_id"]], expect=409)
        self.assertError(body, 409)
        nc = body["node_conflict"]
        self.assertEqual(nc["node_counters"][self.prompt["persistent_id"]], self.counters[self.prompt["persistent_id"]] + 1)
        self.assertEqual(nc["nodes"][0]["persistent_id"], self.prompt["persistent_id"])

    def test_plate_update_derives_md(self):
        pid = self.prompt["persistent_id"]
        plate = md_to_plate("Hello {{abc.first_name}}\nline two")
        self.call("POST", f"/branches/{self.fork['id']}/operations",
                  {"op": {"type": "promptUpdated", "nodeId": pid, "update": {"prompt": plate}},
                   "expected_node_counters": {pid: self.counters[pid]}})
        node = next(n for n in self.call("GET", f"/branches/{self.fork['id']}")["nodes"] if n["persistent_id"] == pid)
        self.assertEqual(node["prompt_md"], "Hello {{abc.first_name}}\nline two")
        bad = self.call("POST", f"/branches/{self.fork['id']}/operations",
                        {"op": {"type": "promptUpdated", "nodeId": pid, "update": {"prompt": {"type": "paragraph"}}},
                         "expected_node_counters": {pid: self.counters[pid] + 1}}, expect=400)
        self.assertError(bad, 400)

    def test_validation_and_protection(self):
        pid = self.prompt["persistent_id"]
        missing = self.call("POST", f"/branches/{self.fork['id']}/operations",
                            {"op": {"type": "promptUpdated", "nodeId": pid, "update": {}}}, expect=400)
        self.assertIn("expected_node_counters", missing["message"])
        g = self.call("GET", f"/branches/{self.main['id']}")
        mpid = next(n for n in g["nodes"] if n["type"] == "prompt")["persistent_id"]
        prot = self.call("POST", f"/branches/{self.main['id']}/operations",
                         {"op": {"type": "promptUpdated", "nodeId": mpid, "update": {"prompt_md": "x"}},
                          "expected_node_counters": g["node_counters"]}, expect=403)
        self.assertError(prot, 403)


class TestCommits(BranchBase):
    def test_commit_and_cursor_pagination(self):
        self.f.commit_page_size = 2
        for i in range(3):
            self.edit(f"v{i}", counter=self.counters[self.prompt["persistent_id"]] + i)
            out = self.call("POST", f"/branches/{self.fork['id']}/commits", {"message": f"edit {i}"})
        self.assertEqual(out["head_commit_message"], "edit 2")
        page1 = self.call("GET", f"/branches/{self.fork['id']}/commits", query={"head_commit_id": out["head_commit"]})
        self.assertEqual(len(page1["commits"]), 2)
        self.assertIsNotNone(page1["next_cursor"])
        page2 = self.call("GET", f"/branches/{self.fork['id']}/commits",
                          query={"head_commit_id": out["head_commit"], "cursor": page1["next_cursor"]})
        self.assertEqual([c["message"] for c in page1["commits"] + page2["commits"]],
                         ["edit 2", "edit 1", "edit 0", "Initial agent"])
        self.assertIsNone(page2["next_cursor"])
        self.assertError(self.call("GET", f"/branches/{self.fork['id']}/commits", expect=400), 400)

    def test_fork_excludes_working_changes(self):
        self.edit("uncommitted")
        self.call("POST", f"/branches/{self.fork['id']}/commits", {"message": "c1"})
        self.edit("still uncommitted", counter=self.counters[self.prompt["persistent_id"]] + 1)
        f2 = self.call("POST", f"/branches/{self.fork['id']}/fork", {"name": "coach/iter-02"}, expect=201)
        node = next(n for n in self.call("GET", f"/branches/{f2['id']}")["nodes"] if n["type"] == "prompt")
        self.assertEqual(node["prompt_md"], "uncommitted")


class TestE2E(BranchBase):
    def scenario(self, persona="Thinks the price is too expensive.", **kw):
        body = {"targetAgentNodePersistentId": self.prompt["persistent_id"], "mode": "agent_isolated", "seeds": [],
                "targetEnvironment": "development", "name": "price-01", "adversarialPrompt": persona,
                "maxAdversaryMessages": 20} | kw
        return self.call("POST", f"/branches/{self.fork['id']}/e2e-scenarios", body, expect=201)["scenario"]

    def run_to_end(self, s):
        rid = self.call("POST", f"/branches/{self.fork['id']}/e2e-scenarios/{s['persistent_id']}/run", {},
                        expect=202)["scenarioRunId"]
        seen = []
        for _ in range(10):
            runs = self.call("GET", f"/branches/{self.fork['id']}/e2e-scenarios/{s['persistent_id']}/runs",
                             query={"limit": 20})["runs"]
            row = next(r for r in runs if r["id"] == rid)
            seen.append(row["result_state"])
            if row["result_state"] not in ("waiting", "generating"):
                return row, seen
        self.fail("never terminal")

    def test_create_list_get(self):
        s = self.scenario()
        self.assertEqual(s["adversarial_prompt"], "Thinks the price is too expensive.")
        lst = self.call("GET", f"/branches/{self.fork['id']}/e2e-scenarios")["scenarios"]
        self.assertEqual([x["persistent_id"] for x in lst], [s["persistent_id"]])
        got = self.call("GET", f"/branches/{self.fork['id']}/e2e-scenarios/{s['persistent_id']}")["scenario"]
        self.assertEqual(got["name"], "price-01")
        self.call("POST", f"/branches/{self.fork['id']}/e2e-scenarios",
                  {"mode": "agent_isolated", "seeds": [], "targetEnvironment": "development", "name": "x"},
                  expect=400)

    def test_poll_states_and_uplift(self):
        s = self.scenario(gradingScope={"mode": "all"})
        row, seen = self.run_to_end(s)
        self.assertEqual(seen[:2], ["waiting", "generating"])
        self.assertEqual(row["result_state"], "audit_failed")
        self.assertEqual(row["commit_id"], self.call("GET", f"/branches/{self.fork['id']}")["branch"]["working_commit"])
        self.assertEqual(len(row["audit_remarks"]), 3)
        self.edit(GOOD % self.f.trigger_pid)  # tested on the working commit, no commit needed
        row2, _ = self.run_to_end(s)
        self.assertEqual(row2["result_state"], "passed")
        msgs = self.call("GET", f"/runs/{row2['target_run_id']}/sessions")["data"]
        transcript = self.call("GET", f"/sessions/{msgs[0]['id']}/messages", query={"sort": "asc"})["data"]
        self.assertIn("value", " ".join(m["content"] for m in transcript).lower())

    def test_grading_scope_selected_and_limit_newest_first(self):
        ns = self.f.northstars[0]["persistent_id"]
        s = self.scenario(gradingScope={"mode": "selected", "northstar_persistent_ids": [ns]})
        row, _ = self.run_to_end(s)
        self.assertEqual([r["northstar_id"] for r in row["audit_remarks"]], [ns])
        self.run_to_end(s)
        runs = self.call("GET", f"/branches/{self.fork['id']}/e2e-scenarios/{s['persistent_id']}/runs",
                         query={"limit": 1})["runs"]
        self.assertEqual(len(runs), 1)
        self.assertNotEqual(runs[0]["id"], row["id"])

    def test_custom_conversation_and_failure(self):
        calls = []

        def conv(agent, scenario, rng):
            calls.append((agent["prompt_md"], scenario["adversarial_prompt"]))
            return {"messages": [{"role": "user", "content": "hi"}], "outcome": {"outcome": "sale"},
                    "remarks": [], "result_state": "passed"}
        self.f.conversation = conv
        row, _ = self.run_to_end(self.scenario())
        self.assertEqual(row["result_state"], "passed")
        self.assertEqual(calls[0][1], "Thinks the price is too expensive.")
        self.f.conversation = lambda a, s, r: 1 / 0
        row, _ = self.run_to_end(self.scenario(name="boom"))
        self.assertEqual((row["result_state"], row["error_code"]), ("failed", "conversation_error"))
        self.f.conversation = lambda a, s, r: {"messages": [], "outcome": {}, "remarks": []}
        row, _ = self.run_to_end(self.scenario(name="empty"))
        self.assertEqual(row["result_state"], "inconclusive")


class TestDeployAndRollback(BranchBase):
    def target(self, env="production"):
        return next(t for t in self.call("GET", f"/workflows/{self.wid}/deployment-targets")["targets"]
                    if t["environment"] == env)

    def ship_candidate(self):
        self.edit(GOOD % self.f.trigger_pid)
        self.call("POST", f"/branches/{self.fork['id']}/commits", {"message": "coach: handle price"})
        t = self.target()
        prev = self.call("GET", f"/workflows/{self.wid}/deployment-targets/{t['id']}/deployments")["deployments"][0]
        d = self.call("POST", f"/workflows/{self.wid}/deployment-targets/{t['id']}/deployments",
                      {"branch_id": self.fork["id"]}, expect=201)
        return t, prev, d

    def test_access_deploy_and_traffic(self):
        t = self.target()
        self.assertTrue(self.call("GET", f"/workflows/{self.wid}/deployment-targets/{t['id']}/deploy-access")["can_deploy"])
        t, prev, d = self.ship_candidate()
        self.assertEqual(d["status"], "published")
        self.assertTrue(d["warnings"])  # another branch than the target's
        latest = self.call("GET", f"/workflows/{self.wid}/deployment-targets/{t['id']}/deployments/latest")
        self.assertEqual(latest["deployment"]["id"], d["id"])
        run = self.f.simulate_call("production")
        self.assertEqual(run["deployment_id"], d["id"])

    def test_rollback_handshake(self):
        t, prev, d = self.ship_candidate()
        url = f"/workflows/{self.wid}/deployment-targets/{t['id']}/traffic-split"
        body = {"entries": [{"deployment_id": prev["id"], "traffic_split": 100}], "main_deployment_id": prev["id"]}
        first = self.call("PUT", url, body)
        self.assertTrue(first["requires_confirmation"])
        self.assertEqual(self.target()["active"][0]["id"], d["id"])  # nothing applied
        self.call("PUT", url, body | {"acknowledge_warnings": True})
        self.assertEqual([a["id"] for a in self.target()["active"]], [prev["id"]])
        self.call("PUT", url, {"entries": [{"deployment_id": prev["id"], "traffic_split": 50}],
                               "main_deployment_id": prev["id"]}, expect=400)

    def test_checks_block_then_fail(self):
        self.f.deployment_checks = ("fail", 2)
        t, prev, d = self.ship_candidate()
        self.assertEqual(d["status"], "checks_in_progress")
        base = f"/workflows/{self.wid}/deployment-targets/{t['id']}"
        self.call("POST", base + "/deployments", {}, expect=409)
        self.call("PUT", base + "/traffic-split", {"entries": [{"deployment_id": prev["id"], "traffic_split": 100}],
                                                   "main_deployment_id": prev["id"]}, expect=409)
        states = [self.call("GET", base + "/deployments/latest")["deployment"]["status"] for _ in range(2)]
        self.assertEqual(states, ["checks_in_progress", "checks_failed"])
        self.assertEqual(self.target()["active"][0]["id"], prev["id"])  # old one still live


if __name__ == "__main__":
    unittest.main()
