"""FakeHR: assets.fake_hr plus the platform behaviours the coach must survive (R04, R20) and the
routes fake_hr leaves out. Extra routes validate bodies and fit responses against vendor/coach-subset.json.

Added behaviour (each is one R20 trap the adapter handles):
- Scenario runs refuse a prompt node with no enabled northstars; forks and new versions start with none.
- `maxAdversaryMessages` defaults to 8 when a scenario omits it.
- `respectBusinessHours` defaults to true; the fake clock is Saturday, so such runs stay `waiting`.
Added routes: northstars (list, create, generate) and custom evals (extract-from-run, create, run, runs),
in branch and version form; run cancel.
Fault injections (tests only): lose_reply(op) runs the request, then answers 502 (a reply lost after the
platform acted); hang_e2e() keeps the next runs `waiting` until cancelled; error_pending() gives the next run
an error_code while result_state stays `waiting`; blank_vars_without_source=True renders the agent's variables
blank in every E2E run whose scenario has no sourceRunId.
"""
import copy
import re
import urllib.parse

from assets.fake_hr import spec as _spec
from assets.fake_hr.buyers import stable_seed
from assets.fake_hr.fake import ApiError, FakeHappyRobot, Response

from . import subset

B, V = "/branches/{branch_id}", ""
EXTRA = [
    ("GET", B + "/nodes/{node_persistent_id}/northstars", "ns_list"),
    ("POST", B + "/nodes/{node_persistent_id}/northstars", "ns_create"),
    ("POST", B + "/nodes/{node_persistent_id}/northstars/generate", "ns_generate"),
    ("POST", B + "/nodes/{node_persistent_id}/custom-evals/extract-from-run", "ce_extract"),
    ("POST", B + "/nodes/{node_persistent_id}/custom-evals", "ce_create"),
    ("POST", B + "/custom-evals/{eval_persistent_id}/run", "ce_run"),
    ("GET", B + "/custom-evals/{eval_persistent_id}/runs", "ce_runs"),
    ("GET", "/nodes/{node_id}/northstars", "ns_list"),
    ("POST", "/nodes/{node_id}/northstars", "ns_create"),
    ("POST", "/nodes/{node_id}/northstars/generate", "ns_generate"),
    ("POST", "/nodes/{node_id}/custom-evals/extract-from-run", "ce_extract"),
    ("POST", "/nodes/{node_id}/custom-evals", "ce_create"),
    ("POST", "/custom-evals/{eval_id}/run", "ce_run"),
    ("GET", "/custom-evals/{eval_id}/runs", "ce_runs"),
    ("GET", "/billing/usage/runs/{run_id}", "bill_run"),
    ("GET", "/workflows/{workflow_id}/experiments", "exp_list"),
    ("POST", "/runs/{run_id}/cancel", "run_cancel"),
]
NEUTRAL = ("bill_run", "exp_list", "run_cancel")  # served in both workspace modes


def _rx(tpl):
    return re.compile("^" + re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(tpl)) + "/?$")


EXTRA_C = [(m, _rx(p), f"{m} {p}", h) for m, p, h in EXTRA]


class FakeHR(FakeHappyRobot):
    def __init__(self, *a, blank_vars_without_source=False, **kw):
        self.ns_store = {}       # (container_id, prompt persistent_id) -> [northstar]
        self.evals, self.eval_runs = {}, {}
        self.experiments = []    # tests append {"status", "environment", ...}
        self.lost, self.e2e_marks = [], []   # lose_reply faults; marks for the next E2E runs
        self.blank_vars_without_source, self._blank_now = blank_vars_without_source, False
        super().__init__(*a, **kw)
        main = self._main_container()
        self.ns_store[(main, self.prompt_pid)] = [
            dict(n, enabled=True, description=[{"type": "paragraph", "children": [{"text": n["name"]}]}])
            for n in self.northstars]

    # ------------------------------------------------------------ helpers
    def _main_container(self):
        if self.mode == "branches":
            return next(b["id"] for b in self.branches.values() if b["name"] == "main")
        return next(v["id"] for v in self.versions.values() if v["is_live"])

    def _container(self, pp):
        """(container id, prompt persistent_id, nodes) for a branch path or a per-version node id."""
        if "branch_id" in pp:
            br = self._branch(pp["branch_id"])
            npid = pp.get("node_persistent_id", self.prompt_pid)
            return br["id"], npid, br["nodes"]
        for v in self.versions.values():
            if pp.get("node_id") in v["nodes"]:
                return v["id"], v["nodes"][pp["node_id"]]["persistent_id"], v["nodes"]
        raise ApiError(404, "Node not found", "node_not_found")

    def _enabled_ns(self, container):
        return [n for n in self.ns_store.get((container, self.prompt_pid), []) if n.get("enabled")]

    # ------------------------------------------------------------ fault injections
    def lose_reply(self, op, times=1, status=502):
        """The next `times` requests to `op` (a vendored op key) run, then answer `status`."""
        self.lost.append({"op": op, "times": times, "status": status})

    def hang_e2e(self, times=1):
        self.e2e_marks += [("hang", None)] * times

    def error_pending(self, times=1, code="runtime_timeout"):
        self.e2e_marks += [("error", code)] * times

    def _take_lost(self, method, path):
        key = subset.op_key(method, urllib.parse.urlsplit(path).path.replace("/api/v2", "", 1))
        f = next((f for f in self.lost if f["op"] == key), None)
        if f:
            f["times"] -= 1
            if f["times"] <= 0:
                self.lost.remove(f)
            return f["status"]
        return None

    def _mark_e2e(self, er_id):
        if self.e2e_marks:
            kind, code = self.e2e_marks.pop(0)
            er = self.e2e_runs[er_id]
            er["held"] = True
            if er.get("target_run_id") in self.runs:
                self.runs[er["target_run_id"]]["status"] = "running"
            if kind == "error":
                er["err_pending"] = code
        return er_id

    # ------------------------------------------------------------ dispatch
    def request(self, method, path, body=None, query=None, headers=None):
        lost = self._take_lost(method, path)
        r = self._dispatch(method, path, body=body, query=query, headers=headers)
        if lost and 200 <= r.status < 300:
            return Response(lost, {"error": "bad_gateway", "message": "upstream reply lost (injected)",
                                   "statusCode": lost}, {})
        return r

    def _dispatch(self, method, path, body=None, query=None, headers=None):
        method = method.upper()
        parsed = urllib.parse.urlsplit(path)
        p = parsed.path[len("/api/v2"):] if parsed.path.startswith("/api/v2") else parsed.path
        hit = next(((key, h, mm.groupdict()) for m, rx, key, h in EXTRA_C
                    for mm in [rx.match(p)] if mm and m == method), None)
        if not hit:
            return super().request(method, path, body=body, query=query, headers=headers)
        self.tick()
        key, handler, pp = hit
        q = dict(urllib.parse.parse_qsl(parsed.query))
        q.update({k: v for k, v in (query or {}).items() if v is not None})
        hdr = {k.lower(): v for k, v in (headers or {"authorization": "Bearer " + self.api_key}).items()}
        out_headers = {}
        try:
            if not re.match(r"^Bearer sk_(live|test)_\S+$", hdr.get("authorization", "")):
                raise ApiError(401, "Missing or invalid API key", "unauthorized")
            self._apply_faults(key, out_headers)
            if handler in NEUTRAL:
                pass
            elif self.mode == "branches" and "branch_id" not in pp:
                raise ApiError(409, "Versions only: this workflow uses branches", "branches_workspace")
            elif self.mode == "versions" and "branch_id" in pp:
                raise ApiError(409, "Branches are not initialized for this workflow", "branch_not_initialized")
            errs = subset.body_errors(key, body) if subset.body_schema(key) is not None else []
            if errs:
                raise ApiError(400, "; ".join(errs[:5]), "invalid_request")
            status, payload = getattr(self, "x_" + handler)(pp, q, body or {})
        except ApiError as e:
            status, payload = e.status, e.body()
            out_headers.update(e.headers)
        s = subset.response_schema(key, status)
        if s is not None:
            payload = _spec.fit(s, payload, self.ts())
            errs = _spec.validate(payload, s)
            if errs:
                self.schema_violations.append((key, status, errs[:5]))
        self.log.append((method, p, status))
        return Response(status, payload, out_headers)

    # ------------------------------------------------------------ northstars
    def _ns_body(self, n, container):
        return {"id": n["id"], "persistent_id": n["persistent_id"], "name": n["name"],
                "description": n.get("description") or [], "category": n["category"],
                "category_config": None, "enabled": n.get("enabled", True), "priority": n.get("priority", "medium"),
                "positive_examples": [], "negative_examples": [], "node_ids": [], "agent_id": None,
                "org_id": self.org_id, "workflow_id": self.wf["id"], "version_id": None,
                "prompt_component_id": None, "folder_id": None, "regenerated_from_northstar_id": None,
                "is_deleted": False, "created_at": self.ts(), "updated_at": self.ts(), "user_feedback": None,
                "branch_id": container if self.mode == "branches" else None,
                "prompt_node_persistent_id": self.prompt_pid}

    def x_ns_list(self, pp, q, b):
        c, npid, _ = self._container(pp)
        return 200, {"data": [self._ns_body(n, c) for n in self.ns_store.get((c, npid), [])],
                     "suggestions": [], "folders": [], "generation_status": None}

    def x_ns_create(self, pp, q, b):
        c, npid, _ = self._container(pp)
        n = {"id": self.uid(), "persistent_id": self.uid(), "name": b["name"], "category": b["category"],
             "description": b["description"], "priority": b.get("priority", "medium"), "enabled": True}
        self.ns_store.setdefault((c, npid), []).append(n)
        return 201, self._ns_body(n, c)

    def x_ns_generate(self, pp, q, b):
        c, npid, _ = self._container(pp)
        have = {n["name"] for n in self.ns_store.get((c, npid), [])}
        for g in self.northstars:
            if g["name"] not in have:
                self.ns_store.setdefault((c, npid), []).append(
                    {"id": self.uid(), "persistent_id": self.uid(), "name": g["name"], "category": g["category"],
                     "description": [{"type": "paragraph", "children": [{"text": g["name"]}]}], "enabled": True})
        return 200, {"ok": True}

    def _graded_northstars(self, gs):
        if gs.get("mode") == "selected":  # map slot-local ids back to the graded set by name
            ids = set(gs.get("northstar_persistent_ids", []))
            names = {n["name"] for lst in self.ns_store.values() for n in lst if n["persistent_id"] in ids}
            return [n for n in self.northstars if n["name"] in names or n["persistent_id"] in ids]
        return super()._graded_northstars(gs)

    # ------------------------------------------------- scenario defaults and refusals
    def _scenario_from_body(self, b, branch_id=None):
        s = super()._scenario_from_body(b, branch_id)
        if "maxAdversaryMessages" not in b:
            s["max_adversary_messages"] = 8  # the platform default (R04)
        s["respect_business_hours"] = b.get("respectBusinessHours", True)  # spec: defaults to true
        return s

    def _business_hours_open(self):
        return self._now.weekday() < 5 and 8 <= self._now.hour < 18

    def _hold(self, er_id, s, b):
        respect = b.get("respectBusinessHours", s.get("respect_business_hours", True))
        if respect and not self._business_hours_open():
            self.e2e_runs[er_id]["held"] = True

    def h_run_scenario(self, pp, q, b):
        br = self._branch(pp["branch_id"])
        if not self._enabled_ns(br["id"]):
            raise ApiError(400, "Scenario runs refuse a prompt with no enabled Northstars", "northstars_required")
        status, out = super().h_run_scenario(pp, q, b)
        self._hold(out["scenarioRunId"], self._scenario(br["id"], pp["scenario_persistent_id"]), b)
        self._mark_e2e(out["scenarioRunId"])
        return status, out

    def h_v_run_scenario(self, pp, q, b):
        v = self._version(b["versionId"])
        if not self._enabled_ns(v["id"]):
            raise ApiError(400, "Scenario runs refuse a version whose prompt has no enabled Northstars",
                           "northstars_required")
        status, out = super().h_v_run_scenario(pp, q, b)
        self._hold(out["scenarioRunId"], self._v_scenario(pp["scenario_id"]), b)
        self._mark_e2e(out["scenarioRunId"])
        return status, out

    def _e2e_view(self, er):
        if er.get("held"):
            er["views"] = 0  # never leaves `waiting` while the workflow is closed (or the run hangs)
            lat, self.e2e_latency_polls = self.e2e_latency_polls, 10 ** 9
            try:
                view = super()._e2e_view(er)
            finally:
                self.e2e_latency_polls = lat
        else:
            view = super()._e2e_view(er)
        if er.get("err_pending"):
            view.update(status="failed", error_code=er["err_pending"],
                        error_message=f"{er['err_pending']}: the run errored before grading")
        if er.get("canceled"):
            view.update(status="canceled")  # result_state stays `waiting`: only the status says it ended
        return view

    # ------------------------------------------------------------ blank variables without sourceRunId
    def _execute_e2e(self, s, nodes, b, **kw):
        self._blank_now = self.blank_vars_without_source and not s.get("source_run_id")
        if self._blank_now:
            b = dict(b, adversarialInputs=dict(b.get("adversarialInputs") or {}, company_name=""))
        try:
            return super()._execute_e2e(s, nodes, b, **kw)
        finally:
            self._blank_now = False

    def _store_run(self, *a, **kw):
        run = super()._store_run(*a, **kw)
        if self._blank_now:
            for o in run["outputs"]:
                if o["node_type"] != "prompt":
                    o["data"] = {k: "" for k in o["data"]}
        return run

    # ------------------------------------------------------------ run cancel
    def x_run_cancel(self, pp, q, b):
        run = self._run(pp["run_id"])
        er = next((e for e in self.e2e_runs.values() if e["target_run_id"] == run["id"]), None)
        if er is not None and er.get("held") and not er.get("canceled"):
            er["canceled"] = True
            run["status"] = "canceled"
            return 200, {"status": "canceled"}
        if er is not None and er.get("held"):
            return 200, {"status": "canceled"}
        raise ApiError(400, "Run is not running", "run_not_running")

    # ------------------------------------------------------------ billing and experiments
    def x_bill_run(self, pp, q, b):
        run = self._run(pp["run_id"])
        n = sum(len(self.sessions[sid]["messages"]) for sid in run["session_ids"])
        total = round(0.5 * n, 2)  # CHOICE: half a credit per message
        return 200, {"run_id": run["id"], "workflow_id": self.wf["id"], "unit": "credits", "total_credits": total,
                     "components": [{"category": "llm", "credits": total, "subcomponents": []}]}

    def x_exp_list(self, pp, q, b):
        self._wf(pp["workflow_id"])
        rows = [dict({"id": self.uid(), "workflow_id": self.wf["id"], "environment": "production", "name": "exp",
                      "description": None, "started_at": None, "completed_at": None, "created_at": self.ts(),
                      "variants": [], "metrics": []}, **e) for e in self.experiments]
        rows = [r for r in rows if not q.get("status") or r["status"] == q["status"]]
        chunk, pg = self._page(rows, q)
        return 200, {"data": chunk, "pagination": pg}

    # ------------------------------------------------------------ custom evals
    def x_ce_extract(self, pp, q, b):
        c, npid, _ = self._container(pp)
        run = self._run(b["run_id"])
        msgs = [m for sid in run["session_ids"] for m in self.sessions[sid]["messages"]]
        idx = next((i for i, m in enumerate(msgs) if m["id"] == b["message_id"]), None)
        if idx is None:
            raise ApiError(404, "Message not found in run", "message_not_found")
        prefix = [{"role": m["role"], "content": m["content"], "turn_index": m["turn_index"]} for m in msgs[:idx]]
        nav = ({"prompt_node_persistent_id": npid} if "branch_id" in pp else {"prompt_node_id": pp["node_id"]})
        return 200, {"messages": prefix, "variables": {}, "suggested_name": f"case-{b['message_id'][:8]}",
                     "source_run_id": run["id"], "navigation_info": dict(nav, workflow_id=self.wf["id"])}

    def x_ce_create(self, pp, q, b):
        c, npid, _ = self._container(pp)
        e = {"id": self.uid(), "persistent_id": self.uid(), "container": c, "name": b["name"],
             "messages": copy.deepcopy(b["test_messages"])}
        self.evals[e["persistent_id"]] = e
        return 201, {"test": {"id": e["id"], "persistent_id": e["persistent_id"], "name": e["name"]}}

    def x_ce_run(self, pp, q, b):
        eid = pp.get("eval_persistent_id") or pp.get("eval_id")
        e = self.evals.get(eid) or next((x for x in self.evals.values() if x["id"] == eid), None)
        if not e:
            raise ApiError(404, "Custom eval not found", "eval_not_found")
        if "branch_id" in pp:
            if e["container"] != pp["branch_id"]:
                raise ApiError(404, "Custom eval not on this branch", "eval_not_found")
            nodes = self._branch(pp["branch_id"])["nodes"]
        else:
            nodes = self._version(b["version_id"])["nodes"]
        prompt = next(n for n in nodes.values() if n["type"] == "prompt").get("prompt_md") or ""
        ids = []
        for k in range(int(b.get("repetitions", 1))):
            rid = self.uid()
            ok = (stable_seed(self.seed, prompt, e["persistent_id"], k, len(self.eval_runs)) % 100) < 50
            self.eval_runs[rid] = {"id": rid, "custom_test_id": e["id"], "eval_persistent_id": e["persistent_id"],
                                   "input_messages": e["messages"], "passed": ok, "seq": len(self.eval_runs),
                                   "output_messages": [{"role": "assistant", "content": "fake reply"}],
                                   "judge_reasoning": "fake: seeded draw on the prompt", "created_at": self.ts()}
            ids.append(rid)
        return 202, {"run_id": ids[0], "run_ids": ids, "batch_id": None}

    def x_ce_runs(self, pp, q, b):
        eid = pp.get("eval_persistent_id") or pp.get("eval_id")
        rows = sorted((r for r in self.eval_runs.values() if eid in (r["eval_persistent_id"], r["custom_test_id"])),
                      key=lambda r: r["seq"], reverse=True)[: int(q.get("limit") or 20)]
        keep = ("id", "custom_test_id", "input_messages", "output_messages", "passed", "judge_reasoning",
                "created_at", "eval_persistent_id")
        return 200, {"runs": [dict({k: r[k] for k in keep}, actual_tool_calls=None, node_overrides=[],
                                   version_id=None) for r in rows]}
