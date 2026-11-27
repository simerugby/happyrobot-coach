"""In-memory fake of the HappyRobot public API v2 (coach subset).

Entry point: FakeHappyRobot(mode="branches"|"versions").request(method, path, body, query, headers).
Every response is built from the vendored response schema (spec.fit) and validated against
it; violations are kept in `schema_violations` (strict=True raises instead).
Places where the spec is silent and the fake chose are tagged `CHOICE:` (listed in README).
"""
import copy
import datetime as dt
import random
import re
import time
import urllib.parse
from http import HTTPStatus

from . import spec
from .buyers import DEFAULT_PERSONAS, VAR_RE, scripted_buyer, stable_seed

WF = "/workflows/{workflow_id}"
DT = WF + "/deployment-targets/{target_id}"
ROUTES = [
    ("GET", "/api-key/describe", "describe_key"),
    ("GET", "/workflows/", "list_workflows"),
    ("GET", WF, "get_workflow"),
    ("GET", WF + "/branches", "list_branches"),
    ("GET", WF + "/runs", "list_runs"),
    ("POST", WF + "/runs", "trigger_run"),
    ("GET", "/branches/{branch_id}", "get_branch"),
    ("POST", "/branches/{branch_id}/fork", "fork_branch"),
    ("POST", "/branches/{branch_id}/operations", "apply_op"),
    ("POST", "/branches/{branch_id}/commits", "commit"),
    ("GET", "/branches/{branch_id}/commits", "list_commits"),
    ("GET", "/branches/{branch_id}/e2e-scenarios", "list_scenarios"),
    ("POST", "/branches/{branch_id}/e2e-scenarios", "create_scenario"),
    ("GET", "/branches/{branch_id}/e2e-scenarios/{scenario_persistent_id}", "get_scenario"),
    ("POST", "/branches/{branch_id}/e2e-scenarios/{scenario_persistent_id}/run", "run_scenario"),
    ("GET", "/branches/{branch_id}/e2e-scenarios/{scenario_persistent_id}/runs", "list_scenario_runs"),
    ("GET", DT[:-len("/{target_id}")], "list_targets"),
    ("GET", DT + "/deploy-access", "deploy_access"),
    ("GET", DT + "/deployments", "list_deployments"),
    ("POST", DT + "/deployments", "deploy"),
    ("GET", DT + "/deployments/latest", "latest_deployment"),
    ("PUT", DT + "/traffic-split", "traffic_split"),
    ("GET", "/runs/{run_id}", "get_run"),
    ("GET", "/runs/{run_id}/sessions", "run_sessions"),
    ("GET", "/runs/{run_id}/nodes", "run_nodes"),
    ("GET", "/runs/{run_id}/outputs/{output_id}", "run_output"),
    ("GET", "/runs/{run_id}/audits", "run_audits"),
    ("GET", "/runs/{run_id}/flags", "run_flags"),
    ("POST", "/runs/{run_id}/mark", "mark_run"),
    ("GET", "/sessions/{session_id}/messages", "session_messages"),
    ("GET", WF + "/versions", "list_versions"),
    ("GET", "/versions/{version_id}/", "get_version"),
    ("GET", "/versions/{version_id}/nodes", "version_nodes"),
    ("PUT", "/versions/{version_id}/nodes/{node_id}", "put_version_node"),
    ("POST", "/versions/{version_id}/fork", "fork_version"),
    ("POST", "/versions/{version_id}/publish", "publish_version"),
    ("POST", "/versions/{version_id}/lock", "lock_version"),
    ("POST", "/versions/{version_id}/unlock", "unlock_version"),
    ("POST", "/e2e-scenarios/", "v_create_scenario"),
    ("POST", "/e2e-scenarios/{scenario_id}/run", "v_run_scenario"),
    ("GET", "/e2e-scenarios/{scenario_id}/runs", "v_list_scenario_runs"),
    ("GET", "/adversarial-tests/runs/{run_id}/messages", "adversarial_messages"),
]
ROUTE_KEYS = [f"{m} {p}" for m, p, _ in ROUTES]
VERSIONS_ONLY = {k for k in ROUTE_KEYS if k.split(" ", 1)[1].startswith(("/versions", "/e2e-scenarios",
                 "/adversarial-tests")) or k.endswith("/versions")}
BRANCHES_ONLY = {k for k in ROUTE_KEYS if "/branches/{branch_id}" in k or "/deployment-targets" in k}


def _compile(tpl):
    t = tpl.rstrip("/") or "/"
    rx = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(t))
    return re.compile("^" + rx + "/?$")


COMPILED = [(m, _compile(p), f"{m} {p}", h) for m, p, h in ROUTES]


class ApiError(Exception):
    def __init__(self, status, message, code=None, extra=None, headers=None):
        super().__init__(message)
        self.status, self.message, self.code = status, message, code
        self.extra, self.headers = extra or {}, headers or {}

    def body(self):
        b = {"error": HTTPStatus(self.status).phrase, "message": self.message, "statusCode": self.status,
             "details": {"code": self.code} if self.code else {}}
        b.update(self.extra)
        return b


class Response:
    def __init__(self, status, body, headers=None):
        self.status, self.json, self.headers = status, body, headers or {}

    def __repr__(self):
        return f"<Response {self.status}>"


# --------------------------------------------------------------- Plate JSON
def md_to_plate(md):
    paras = []
    for line in (md or "").split("\n"):
        children, pos = [], 0
        for m in VAR_RE.finditer(line):
            if m.start() > pos:
                children.append({"text": line[pos:m.start()]})
            children.append({"type": "variable", "children": [{"text": ""}],
                             "group_id": m.group(1), "variable_id": m.group(2)})
            pos = m.end()
        if pos < len(line) or not children:
            children.append({"text": line[pos:]})
        paras.append({"type": "paragraph", "children": children})
    return paras


def plate_to_md(plate):
    if plate is None:
        return None
    lines = []
    for p in plate:
        parts = []
        for c in p.get("children", []):
            if c.get("type") == "variable":
                parts.append("{{%s.%s}}" % (c.get("group_id"), c.get("variable_id")))
            else:
                parts.append(c.get("text", ""))
        lines.append("".join(parts))
    return "\n".join(lines)


def check_plate(plate, field):
    if plate is None:
        return
    ok = isinstance(plate, list) and all(
        isinstance(p, dict) and p.get("type") == "paragraph" and isinstance(p.get("children"), list) for p in plate)
    if not ok:  # CHOICE: the spec states the Paragraph[] shape only in prose; the fake enforces it
        raise ApiError(400, f"{field} must be a flat Paragraph[] array", "invalid_plate")


def render(md, variables):
    return VAR_RE.sub(lambda m: str(variables.get(f"{m.group(1)}.{m.group(2)}", m.group(0))), md or "")


WEAK_PROMPT = ("You are a sales agent for FreightCo calling {{%s.company_name}}.\n"
               "Tell the customer about our freight services and get them to buy.\n"
               "Be brief.")


class FakeHappyRobot:
    def __init__(self, mode="branches", conversation=None, seed=0, engine="v3", strict=False,
                 protect_main=True, e2e_latency_polls=2, deployment_checks=None, seed_runs=12,
                 commit_page_size=20, fork_copies_scenarios=False, traffic_warnings=True, sleep=time.sleep):
        assert mode in ("branches", "versions")
        self.mode, self.strict, self.sleep = mode, strict, sleep
        self.rng = random.Random(seed)
        self.seed = seed
        self.conversation = conversation or scripted_buyer
        self.protect_main = protect_main
        self.e2e_latency_polls = e2e_latency_polls
        self.deployment_checks = deployment_checks  # None | ("pass"|"fail", polls)
        self.commit_page_size = commit_page_size
        self.fork_copies_scenarios = fork_copies_scenarios
        self.traffic_warnings = traffic_warnings
        self.api_key = "sk_test_fake0000000000"
        self.faults = []
        self.log = []
        self.schema_violations = []
        self._now = dt.datetime(2026, 11, 28, 9, 0, 0, tzinfo=dt.timezone.utc)
        self._persona_i = 0
        self.org_id = self.uid()
        self.wf = {"id": self.uid(), "name": "Weak Sales Agent", "slug": "weak-sales-agent", "timestamp": self.ts()}
        self.branches, self.commits, self.scenarios, self.e2e_runs = {}, {}, {}, {}
        self.runs, self.sessions, self.versions, self.targets = {}, {}, {}, {}
        self.northstars = []
        self._seed_world(engine)
        for _ in range(seed_runs):
            self.simulate_call("production")

    # ---------------------------------------------------------------- utils
    def uid(self):
        return spec.new_uuid(self.rng)

    def ts(self):
        return self._now.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def tick(self, seconds=1):
        self._now += dt.timedelta(seconds=seconds)

    def _seed_nodes(self):
        trig, prompt = self.uid(), self.uid()
        nodes = {
            trig: {"id": self.uid(), "persistent_id": trig, "type": "action", "name": "Inbound call",
                   "parent_id": None, "sort_index": 0},
            prompt: {"id": self.uid(), "persistent_id": prompt, "type": "prompt", "name": "Sales agent",
                     "parent_id": trig, "sort_index": 1, "prompt_md": WEAK_PROMPT % trig,
                     "prompt": md_to_plate(WEAK_PROMPT % trig), "inbound_prompt": None, "inbound_prompt_md": None,
                     "initial_message": md_to_plate("Hi, this is FreightCo. Do you have a minute?"),
                     "initial_message_uninterruptible": False, "receiving_initial_message": None,
                     "model": {"type": "static", "static": {"id": "gpt-4.1", "name": "GPT-4.1"}}},
        }
        self.trigger_pid, self.prompt_pid = trig, prompt
        edges = [{"kind": "child", "from_node_persistent_id": trig, "to_node_persistent_id": prompt,
                  "created_at": self.ts(), "updated_at": self.ts(), "deleted_at": None}]
        return nodes, edges

    def _seed_world(self, engine):
        nodes, edges = self._seed_nodes()
        for name, cat in (("Closed the sale", "notes"), ("Handled every objection", "notes"),
                          ("Asked discovery questions", "sequential")):
            self.northstars.append({"persistent_id": self.uid(), "id": self.uid(), "name": name, "category": cat})
        if self.mode == "branches":
            b = self._new_branch("main", None, nodes, edges, {pid: 1 for pid in nodes}, 1)
            self._commit(b, "Initial agent")
            for env in ("production", "development"):
                t = {"id": self.uid(), "environment": env, "branch_name": "main", "deployments": [],
                     "main": None, "checks": None}
                self.targets[t["id"]] = t
                self._create_deployment(t, b, force_publish=True)
        else:
            self.main_branch_stub = {"id": self.uid(), "name": "main", "head_commit": None, "working_commit": None,
                                     "forked_from_branch_id": None, "can_archive": False}
            v = self._new_version(1, nodes, engine)
            v.update(is_published=True, is_live=True, environment="production", locked=True,
                     published_at=self.ts())

    # ------------------------------------------------------------ dispatch
    def request(self, method, path, body=None, query=None, headers=None):
        method = method.upper()
        self.tick()
        parsed = urllib.parse.urlsplit(path)
        p = parsed.path
        if p.startswith("/api/v2"):
            p = p[len("/api/v2"):] or "/"
        q = dict(urllib.parse.parse_qsl(parsed.query))
        q.update({k: v for k, v in (query or {}).items() if v is not None})
        headers = {k.lower(): v for k, v in (headers or {"authorization": "Bearer " + self.api_key}).items()}
        op_key, out_headers = None, {}
        try:
            match = None
            for m, rx, key, handler in COMPILED:
                mm = rx.match(p)
                if mm and m == method:
                    match = (key, handler, mm.groupdict())
                    break
            if not match:
                raise ApiError(404, f"Route {method}:{p} not found", "route_not_found")
            op_key, handler, path_params = match
            auth = headers.get("authorization", "")
            if not re.match(r"^Bearer sk_(live|test)_\S+$", auth):
                raise ApiError(401, "Missing or invalid API key", "unauthorized")
            self._apply_faults(op_key, out_headers)
            if self.mode == "branches" and op_key in VERSIONS_ONLY:
                raise ApiError(409, "Versions only: this workflow uses branches", "branches_workspace")
            if self.mode == "versions" and op_key in BRANCHES_ONLY:
                raise ApiError(409, "Branches are not initialized for this workflow", "branch_not_initialized")
            q = self._coerce_query(op_key, q)
            self._check_path(op_key, path_params)
            bs = spec.body_schema(op_key)
            if bs is not None:
                if body is None and (spec.ops()[op_key].get("requestBody") or {}).get("required") \
                        and bs.get("required"):
                    raise ApiError(400, "body is required", "invalid_request")
                errs = spec.validate(body if body is not None else {}, bs, "body")
                if errs:
                    raise ApiError(400, "; ".join(errs[:5]), "invalid_request", {"details": {"errors": errs[:20]}})
            status, payload = getattr(self, "h_" + handler)(path_params, q, body or {})
            payload = self._fit(op_key, status, payload)
        except ApiError as e:
            status, payload = e.status, e.body()
            out_headers.update(e.headers)
            if op_key and spec.response_schema(op_key, status) is not None:
                payload = self._fit(op_key, status, payload)
        self.log.append((method, p, status))
        return Response(status, payload, out_headers)

    def _fit(self, op_key, status, payload):
        s = spec.response_schema(op_key, status)
        if s is None:
            return payload
        out = spec.fit(s, payload, self.ts())
        errs = spec.validate(out, s)
        if errs:
            self.schema_violations.append((op_key, status, errs[:5]))
            if self.strict:
                raise AssertionError(f"{op_key} {status}: {errs[:5]}")
        return out

    def _coerce_query(self, op_key, q):
        out = {}
        for prm in spec.params(op_key, "query"):
            name, s = prm["name"], prm.get("schema", {})
            if name not in q:
                if prm.get("required"):
                    raise ApiError(400, f"querystring must have required property '{name}'", "invalid_request")
                if "default" in s:
                    out[name] = s["default"]
                continue
            v = q[name]
            if s.get("type") == "integer":
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    raise ApiError(400, f"querystring/{name} must be integer", "invalid_request")
            errs = spec.validate(v, s, "querystring." + name)
            if errs:
                raise ApiError(400, errs[0], "invalid_request")
            out[name] = v
        return out

    def _check_path(self, op_key, pp):
        for prm in spec.params(op_key, "path"):
            errs = spec.validate(pp.get(prm["name"]), prm.get("schema", {}), "params." + prm["name"])
            if errs:
                raise ApiError(400, errs[0], "invalid_request")

    # --------------------------------------------------------------- faults
    def inject(self, kind, op="*", times=1, status=None, retry_after=1, latency=0.0):
        """kind: rate_limit | server_error | latency | publish_refusal | conflict. times=None = forever."""
        assert kind in ("rate_limit", "server_error", "latency", "publish_refusal", "conflict")
        self.faults.append({"kind": kind, "op": op, "times": times, "status": status,
                            "retry_after": retry_after, "latency": latency})

    def chaos(self, rate, kinds=("rate_limit", "server_error"), seed=0):
        self._chaos = (rate, kinds, random.Random(seed))

    def clear_faults(self):
        self.faults, self._chaos = [], None

    _chaos = None

    def _apply_faults(self, op_key, out_headers):
        for f in list(self.faults):
            if f["op"] != "*" and f["op"] != op_key and not op_key.startswith(f["op"]):
                continue
            if f["kind"] in ("publish_refusal",) and op_key != "POST /versions/{version_id}/publish":
                continue
            if f["kind"] == "conflict" and op_key != "POST /branches/{branch_id}/operations":
                continue
            if f["times"] is not None:
                f["times"] -= 1
                if f["times"] <= 0:
                    self.faults.remove(f)
            self._fire(f["kind"], f, out_headers)
        if self._chaos:
            rate, kinds, rng = self._chaos
            if rng.random() < rate:
                self._fire(rng.choice(kinds), {"status": None, "retry_after": 1, "latency": 0}, out_headers)

    def _fire(self, kind, f, out_headers):
        if kind == "latency":
            self.sleep(f["latency"])
            self.tick(int(f["latency"]))
        elif kind == "rate_limit":
            ra = str(f["retry_after"])
            raise ApiError(429, "Rate limit exceeded", "rate_limited", {"details": {"code": "rate_limited",
                           "retry_after": f["retry_after"]}}, {"Retry-After": ra})
        elif kind == "server_error":
            raise ApiError(f["status"] or 500, "Internal server error (injected)", "internal")
        elif kind == "publish_refusal":
            raise ApiError(400, "Workflow engine v2 versions cannot be published through the public API",
                           "engine_v2_publish_unsupported")
        elif kind == "conflict":
            self._force_conflict = True

    _force_conflict = False

    # ----------------------------------------------------------- lookups
    def _wf(self, wid):
        if wid not in (self.wf["id"], self.wf["slug"]):
            raise ApiError(404, "Workflow not found", "workflow_not_found")
        return self.wf

    def _branch(self, bid):
        if bid not in self.branches:
            raise ApiError(404, "Branch not found", "branch_not_found")
        return self.branches[bid]

    def _target(self, pp):
        self._wf(pp["workflow_id"])
        t = self.targets.get(pp["target_id"])
        if not t:
            raise ApiError(404, "Deployment target not found", "target_not_found")
        return t

    def _run(self, rid):
        if rid not in self.runs:
            raise ApiError(404, "Run not found", "run_not_found")
        return self.runs[rid]

    def _version(self, vid):
        for v in self.versions.values():
            if vid in (v["id"], v["slug"]):
                return v
        raise ApiError(404, "Version not found", "version_not_found")

    # ------------------------------------------------------------ pagination
    @staticmethod
    def _page(items, q, camel=False):
        page, size = int(q.get("page", 1)), int(q.get("page_size", 50))
        total = len(items)
        pages = (total + size - 1) // size
        chunk = items[(page - 1) * size: page * size]
        if camel:
            pg = {"page": page, "pageSize": size, "totalPages": pages, "totalRecords": total,
                  "hasNextPage": page < pages, "hasPreviousPage": page > 1}
        else:
            pg = {"page": page, "page_size": size, "total_pages": pages, "total_records": total,
                  "has_next_page": page < pages, "has_previous_page": page > 1}
        return chunk, pg

    @staticmethod
    def _sorted(items, q, key="timestamp", default="desc"):
        return sorted(items, key=lambda x: x[key], reverse=(q.get("sort", default) == "desc"))

    # ------------------------------------------------------- workflow level
    def h_describe_key(self, pp, q, b):
        return 200, {"id": "key_fake", "orgId": self.org_id, "org_slug": "fake-org", "org_name": "Fake Org",
                     "name": "fake key", "prefix": "sk_test_", "lastFour": self.api_key[-4:],
                     "createdAt": "2026-11-27T00:00:00.000Z", "expiresAt": None, "lastUsedAt": self.ts(),
                     "revokedAt": None}

    def _version_summary(self, v):
        return {k: v[k] for k in ("id", "name", "slug", "version_number", "is_published", "is_live",
                                  "environment", "published_at", "timestamp")} | {
            "workflow_version": 2 if v["engine"] == "v2" else 3}  # spec: engine version, 2 = legacy

    def _wf_body(self):
        live = next((v for v in self.versions.values() if v["is_live"] and v["environment"] == "production"), None)
        newest = max(self.versions.values(), key=lambda v: v["version_number"], default=None)
        body = dict(self.wf, org_id=self.org_id, tag_ids=[], folder_id=None,
                    latest_version=self._version_summary(newest) if newest else None,
                    live_version=self._version_summary(live) if live else None)
        if self.mode == "branches":
            body["deployment_targets"] = [self._target_body(t) for t in self.targets.values()]
        return body

    def h_list_workflows(self, pp, q, b):
        items = [self._wf_body()]
        if q.get("search") and q["search"].lower() not in self.wf["name"].lower():
            items = []
        chunk, pg = self._page(items, q)
        return 200, {"data": chunk, "pagination": pg}

    def h_get_workflow(self, pp, q, b):
        self._wf(pp["workflow_id"])
        return 200, self._wf_body()

    def h_list_branches(self, pp, q, b):
        self._wf(pp["workflow_id"])
        if self.mode == "versions":  # CHOICE: version workspaces show one uninitialized branch
            return 200, [self.main_branch_stub]
        return 200, [{k: br[k] for k in ("id", "name", "head_commit", "working_commit",
                                         "forked_from_branch_id")} | {"can_archive": br["name"] != "main"}
                     for br in self.branches.values()]

    # -------------------------------------------------------------- branches
    def _new_branch(self, name, parent, nodes, edges, counters, gc):
        b = {"id": self.uid(), "name": name, "head_commit": None, "working_commit": self.uid(),
             "forked_from_branch_id": parent, "nodes": copy.deepcopy(nodes), "edges": copy.deepcopy(edges),
             "node_counters": dict(counters), "graph_counter": gc, "frozen_ids": set(),
             "head_commit_message": None}
        self.branches[b["id"]] = b
        return b

    def _commit(self, b, message):
        cid = b["working_commit"]
        self.commits[cid] = {"id": cid, "message": message, "committed_at": self.ts(), "author_name": "API key",
                             "parent_ids": [b["head_commit"]] if b["head_commit"] else [],
                             "graph": copy.deepcopy({k: b[k] for k in ("nodes", "edges", "node_counters",
                                                                        "graph_counter")})}
        b["head_commit"], b["working_commit"], b["head_commit_message"] = cid, self.uid(), message
        b["frozen_ids"] = {n["id"] for n in b["nodes"].values()}
        return self.commits[cid]

    def _branch_obj(self, b):
        return {"id": b["id"], "name": b["name"], "head_commit": b["head_commit"],
                "working_commit": b["working_commit"], "can_archive": b["name"] != "main", "org_id": self.org_id,
                "can_amend": False, "head_commit_message": b["head_commit_message"], "workflow_id": self.wf["id"]}

    def _node_body(self, n):
        body = dict(n, slug=re.sub(r"\W+", "-", n["name"].lower()), org_id=self.org_id,
                    use_case_id=self.wf["id"], is_complete=True, timestamp=self.ts(), is_deleted=False,
                    is_deactivated=False, configuration={}, staging_configuration={},
                    development_configuration={}, node_component_input_mapping={}, use_custom_llm=False)
        return body

    def h_get_branch(self, pp, q, b):
        br = self._branch(pp["branch_id"])
        return 200, {"node_counters": br["node_counters"], "graph_counter": br["graph_counter"],
                     "branch": self._branch_obj(br), "nodes": [self._node_body(n) for n in br["nodes"].values()],
                     "edges": br["edges"], "workflow_version": 3}

    def h_fork_branch(self, pp, q, b):
        base = self._branch(pp["branch_id"])
        if base["head_commit"] is None:
            raise ApiError(409, "Branch has no committed HEAD", "no_head_commit")
        if any(x["name"] == b["name"] for x in self.branches.values()):
            raise ApiError(409, f"Branch {b['name']} already exists", "branch_exists")
        g = self.commits[base["head_commit"]]["graph"]
        nb = self._new_branch(b["name"], base["id"], g["nodes"], g["edges"], g["node_counters"], g["graph_counter"])
        nb["head_commit"] = base["head_commit"]
        nb["head_commit_message"] = base["head_commit_message"]
        nb["frozen_ids"] = {n["id"] for n in nb["nodes"].values()}
        if self.fork_copies_scenarios:
            for s in [s for s in self.scenarios.values() if s["branch_id"] == base["id"]]:
                c = dict(copy.deepcopy(s), branch_id=nb["id"], id=self.uid())
                self.scenarios[(nb["id"], c["persistent_id"])] = c
        return 201, {"id": nb["id"], "name": nb["name"], "head_commit": nb["head_commit"],
                     "working_commit": nb["working_commit"], "can_archive": True}

    def _check_writable(self, br):
        if self.protect_main and br["name"] == "main":  # CHOICE: main is the protected target branch
            raise ApiError(403, "Protected branches refuse API key edits; fork it first", "branch_protected")

    def h_apply_op(self, pp, q, b):
        br = self._branch(pp["branch_id"])
        self._check_writable(br)
        op, expected = b["op"], b["expected_node_counters"]
        if op["type"] not in ("promptUpdated", "nodeRenamed"):
            raise ApiError(400, f"The fake implements promptUpdated and nodeRenamed only, not {op['type']}",
                           "unsupported_in_fake")
        nid = op.get("nodeId")
        if nid not in br["nodes"]:
            raise ApiError(404, f"Node {nid} not found on branch", "node_not_found")
        if nid not in expected:  # CHOICE: the edited node must be listed (spec silent)
            raise ApiError(400, f"expected_node_counters must include the edited node {nid}", "invalid_request")
        stale = [k for k, v in expected.items() if br["node_counters"].get(k) != v]
        if stale or self._force_conflict:
            self._force_conflict = False
            stale = stale or [nid]
            raise ApiError(409, "Node counters are stale; refresh the indicated nodes or reload the graph",
                           "node_conflict", {"node_conflict": {
                               "node_counters": {k: br["node_counters"][k] for k in stale if k in br["node_counters"]},
                               "nodes": [self._node_body(br["nodes"][k]) for k in stale if k in br["nodes"]]}})
        node = br["nodes"][nid]
        if op["type"] == "nodeRenamed":
            node["name"] = op.get("name") or op.get("newName") or node["name"]
        else:
            if node["type"] != "prompt":
                raise ApiError(400, "promptUpdated targets a prompt node", "invalid_request")
            self._apply_prompt_update(node, op.get("update") or {})
        if node["id"] in br["frozen_ids"]:
            node["id"] = self.uid()  # a new revision after a commit
        br["node_counters"][nid] += 1
        prev = br["graph_counter"]
        br["graph_counter"] += 1
        return 200, {"node_counters": br["node_counters"], "graph_counter": br["graph_counter"],
                     "success": True, "previous_graph_counter": prev}

    @staticmethod
    def _apply_prompt_update(node, up):
        for f in ("prompt", "inbound_prompt", "initial_message", "receiving_initial_message"):
            if f in up:
                check_plate(up[f], f)
        # CHOICE: Plate is the source of truth; *_md is derived from it. When only *_md is sent,
        # the Plate is derived by parsing {{group.var}} refs. When both are sent, Plate wins.
        for plate_f, md_f in (("prompt", "prompt_md"), ("inbound_prompt", "inbound_prompt_md")):
            if plate_f in up:
                node[plate_f] = up[plate_f]
                node[md_f] = plate_to_md(up[plate_f])
            elif md_f in up:
                node[md_f] = up[md_f]
                node[plate_f] = md_to_plate(up[md_f]) if up[md_f] is not None else None
        for f in ("initial_message", "receiving_initial_message", "initial_message_uninterruptible", "model"):
            if f in up:
                node[f] = up[f]

    def h_commit(self, pp, q, b):
        br = self._branch(pp["branch_id"])
        self._check_writable(br)
        self._commit(br, b["message"])  # CHOICE: an empty commit is allowed
        return 200, self._branch_obj(br)

    def h_list_commits(self, pp, q, b):
        self._branch(pp["branch_id"])
        head = q["head_commit_id"]
        if head not in self.commits:
            raise ApiError(404, "Commit not found", "commit_not_found")
        chain, seen, todo = [], set(), [head]
        while todo:
            c = self.commits[todo.pop(0)]
            if c["id"] in seen:
                continue
            seen.add(c["id"])
            chain.append(c)
            todo.extend(c["parent_ids"])
        if q.get("search"):
            chain = [c for c in chain if q["search"].lower() in c["message"].lower()]
        start = 0
        if q.get("cursor"):
            ids = [c["id"] for c in chain]
            if q["cursor"] not in ids:
                raise ApiError(400, "Unknown cursor", "invalid_cursor")
            start = ids.index(q["cursor"]) + 1
        page = chain[start:start + self.commit_page_size]
        more = start + self.commit_page_size < len(chain)
        return 200, {"commits": [{k: c[k] for k in ("id", "message", "committed_at", "author_name", "parent_ids")}
                                 for c in page], "next_cursor": page[-1]["id"] if more else None}

    # ------------------------------------------------------------- scenarios
    def _scenario_from_body(self, b, branch_id=None):
        if b.get("targetAgentNodePersistentId") not in (self.prompt_pid, self.trigger_pid):
            # CHOICE: both the prompt node and its parent are accepted as the "agent node"
            raise ApiError(400, "targetAgentNodePersistentId is not an agent node of this graph", "invalid_target")
        gs = b.get("gradingScope") or {"mode": "all"}
        return {"id": self.uid(), "persistent_id": self.uid(), "branch_id": branch_id, "is_tree_revision": False,
                "org_id": self.org_id, "target_use_case_id": self.wf["id"],
                "target_agent_node_persistent_id": b["targetAgentNodePersistentId"], "mode": b["mode"],
                "seeds": b["seeds"], "node_overrides": b.get("nodeOverrides", []),
                "adversarial_input_definitions": b.get("adversarialInputDefinitions", []),
                "target_environment": b["targetEnvironment"], "grading_scope": gs, "name": b["name"],
                "description": b.get("description", ""), "adversarial_prompt": b.get("adversarialPrompt", ""),
                "adversarial_model": b.get("adversarialModel", "fake-scripted-buyer"),
                "target_email_address": b.get("targetEmailAddress"),
                "opening_message": b.get("openingMessage", ""), "variables": {},
                "max_adversary_messages": b.get("maxAdversaryMessages", 20),
                "timeout_seconds": b.get("timeoutSeconds", 600),
                "respect_business_hours": b.get("respectBusinessHours", False),
                "secondary_personas": b.get("secondaryPersonas", []), "is_deleted": False, "enabled": True,
                "created_by": None, "created_by_api_key": None, "created_by_entity": "api_key",
                "created_at": self.ts(), "updated_at": self.ts(), "source_run_id": b.get("sourceRunId"),
                "graph_path": [], "folder_id": b.get("folderId")}

    def _scenario(self, bid, spid):
        s = self.scenarios.get((bid, spid))
        if not s:
            raise ApiError(404, "E2E scenario not found", "scenario_not_found")
        return s

    def h_list_scenarios(self, pp, q, b):
        self._branch(pp["branch_id"])
        return 200, {"scenarios": [s for (bid, _), s in self.scenarios.items() if bid == pp["branch_id"]]}

    def h_create_scenario(self, pp, q, b):
        br = self._branch(pp["branch_id"])
        s = self._scenario_from_body(b, br["id"])
        self.scenarios[(br["id"], s["persistent_id"])] = s
        return 201, {"scenario": s}

    def h_get_scenario(self, pp, q, b):
        return 200, {"scenario": self._scenario(pp["branch_id"], pp["scenario_persistent_id"])}

    def h_run_scenario(self, pp, q, b):
        br = self._branch(pp["branch_id"])
        s = self._scenario(br["id"], pp["scenario_persistent_id"])
        # "Runs against the branch's working commit": snapshot the working graph now.
        er = self._execute_e2e(s, br["nodes"], b, commit_id=br["working_commit"], branch=br,
                               source=f"branch:{br['id']}")
        return 202, {"scenarioRunId": er["id"], "workflowId": self.wf["id"]}

    def h_list_scenario_runs(self, pp, q, b):
        self._branch(pp["branch_id"])
        self._scenario(pp["branch_id"], pp["scenario_persistent_id"])
        return 200, {"runs": self._scenario_runs(pp["scenario_persistent_id"], q, branch_id=pp["branch_id"])}

    def _scenario_runs(self, spid, q, branch_id=None):
        rows = [r for r in self.e2e_runs.values() if r["scenario_persistent_id"] == spid
                and (branch_id is None or r["branch_id"] == branch_id)]
        rows.sort(key=lambda r: r["seq"], reverse=True)  # newest first
        return [self._e2e_view(r) for r in rows[: int(q.get("limit") or 20)]]  # CHOICE: default limit 20

    def _agent_for(self, nodes, variables):
        n = next(n for n in nodes.values() if n["type"] == "prompt")
        return {"node_persistent_id": n["persistent_id"], "name": n["name"], "prompt_md": n.get("prompt_md"),
                "prompt_rendered": render(n.get("prompt_md"), variables),
                "initial_message": render(plate_to_md(n.get("initial_message")), variables),
                "model": n.get("model")}

    def _graded_northstars(self, gs):
        mode = gs.get("mode", "all")
        if mode == "selected":
            return [n for n in self.northstars if n["persistent_id"] in gs.get("northstar_persistent_ids", [])]
        if mode == "by_category":
            return [n for n in self.northstars if n["category"] in gs.get("categories", [])]
        return list(self.northstars)

    def _converse(self, nodes, persona, opening, max_msgs, mode, inputs, northstars, name, seed_key):
        variables = {f"{self.trigger_pid}.company_name": inputs.get("company_name", "Acme Logistics")}
        agent = self._agent_for(nodes, variables)
        sc = {"name": name, "adversarial_prompt": persona, "opening_message": opening,
              "max_adversary_messages": max_msgs, "mode": mode, "inputs": inputs, "northstars": northstars}
        rng = random.Random(stable_seed(self.seed, seed_key, agent["prompt_md"], persona))
        return self.conversation(agent, sc, rng)

    def _execute_e2e(self, s, nodes, b, commit_id=None, branch=None, version=None, source=""):
        ns = self._graded_northstars(s["grading_scope"])
        seq = len(self.e2e_runs) + 1
        error = None
        try:
            conv = self._converse(nodes, s["adversarial_prompt"], s["opening_message"], s["max_adversary_messages"],
                                  s["mode"], b.get("adversarialInputs") or {}, ns, s["name"], f"e2e{seq}")
        except Exception as e:  # noqa: BLE001 - any conversation failure is a failed run
            conv, error = {"messages": [], "outcome": {}, "remarks": []}, repr(e)[:500]
        run = self._store_run(nodes, conv, environment=s["target_environment"], is_e2e=True, source=source,
                              commit_id=commit_id, version_id=version["id"] if version else None, northstars=ns)
        by_id = {n["persistent_id"]: n for n in ns}
        remarks = [{"id": self.uid(), "northstar_id": r["northstar_persistent_id"],
                    "northstar_name": by_id.get(r["northstar_persistent_id"], {}).get("name", "?"),
                    "grade": r.get("grade"), "correction": r.get("correction") or None,
                    "correction_reason": r.get("correction_reason") or None} for r in conv.get("remarks", [])]
        grades = [r["grade"] for r in remarks]
        if error:
            final = "failed"
        elif conv.get("result_state"):
            final = conv["result_state"]
        elif not any(g in ("passed", "failed") for g in grades):
            final = "inconclusive"  # CHOICE: nothing graded -> inconclusive
        elif "failed" in grades:
            final = "audit_failed"  # CHOICE: any failed remark -> audit_failed, else passed
        else:
            final = "passed"
        er = {"id": self.uid(), "seq": seq, "scenario_id": s["id"], "scenario_persistent_id": s["persistent_id"],
              "branch_id": branch["id"] if branch else None, "branch_name": branch["name"] if branch else None,
              "commit_id": commit_id, "target_run_id": run["id"], "final": final, "remarks": remarks,
              "error": error, "views": 0, "created_at": self.ts(), "version": version,
              "snapshot": {"inputs": b.get("adversarialInputs") or {}, "prompt": s["adversarial_prompt"],
                           "opening_message": s["opening_message"], "secondary_personas": s["secondary_personas"]},
              "messages": conv.get("messages", [])}
        self.e2e_runs[er["id"]] = er
        return er

    def _e2e_view(self, er):
        er["views"] += 1
        done = er["views"] > self.e2e_latency_polls
        state = er["final"] if done else ("waiting" if er["views"] == 1 else "generating")
        v = er["version"]
        return {"id": er["id"], "scenario_id": er["scenario_id"], "adversarial_input_snapshot": er["snapshot"],
                "suite_run_id": None, "target_version_id": v["id"] if v else None, "commit_id": er["commit_id"],
                "target_run_id": er["target_run_id"],
                "status": ("failed" if er["error"] else "completed") if done else "running",
                "error_code": "conversation_error" if (done and er["error"]) else None,
                "error_message": er["error"] if done else None, "created_by": None, "created_at": er["created_at"],
                "updated_at": self.ts(), "started_at": er["created_at"], "completed_at": self.ts() if done else None,
                "scenario_persistent_id": er["scenario_persistent_id"],
                "target_version_name": v["name"] if v else None,
                "target_version_number": v["version_number"] if v else None,
                "target_version_is_live": v["is_live"] if v else None, "branch_name": er["branch_name"],
                "target_run_status": "completed" if done else "running", "result_state": state,
                "audit_status": "completed" if done else "pending", "audit_remarks": er["remarks"] if done else []}

    # ------------------------------------------------------------------ runs
    def _store_run(self, nodes, conv, environment, is_e2e, source, commit_id=None, deployment_id=None,
                   version_id=None, northstars=None):
        rid, sid = self.uid(), self.uid()
        agent = next(n for n in nodes.values() if n["type"] == "prompt")
        msgs = [{"id": self.uid(), "session_id": sid, "role": m["role"], "status": "completed",
                 "content": m["content"], "timestamp": self.ts(), "is_filler": False, "is_interrupted": False,
                 "tool_calls": None, "artifacts": None, "turn_index": i} for i, m in enumerate(conv["messages"])]
        self.sessions[sid] = {"id": sid, "run_id": rid, "messages": msgs}
        outputs = []
        for n in sorted(nodes.values(), key=lambda n: n["sort_index"]):
            data = conv.get("outcome", {}) if n["type"] == "prompt" else {"company_name": "Acme Logistics"}
            outputs.append({"id": self.uid(), "node_id": n["id"], "node_persistent_id": n["persistent_id"],
                            "name": n["name"], "node_type": n["type"], "data": data, "input": {},
                            "session_id": sid if n["type"] == "prompt" else None})
        by_id = {x["persistent_id"]: x for x in (northstars or self.northstars)}
        audits = [{"id": self.uid(), "northstar_name": by_id.get(r["northstar_persistent_id"], {}).get("name", "?"),
                   "grade": r.get("grade"), "correction": r.get("correction") or None,
                   "correction_reason": r.get("correction_reason") or None, "message_ids": [], "status": "open"}
                  for r in conv.get("remarks", [])]
        run = {"id": rid, "status": "completed", "org_id": self.org_id, "timestamp": self.ts(),
               "use_case_id": self.wf["id"], "workflow_id": self.wf["id"], "version_id": version_id,
               "deployment_id": deployment_id, "commit_id": commit_id, "execution_environment": environment,
               "annotation": None, "completed_at": self.ts(), "input_tokens": 0, "output_tokens": 0,
               "is_e2e_test": is_e2e, "data": conv.get("outcome", {}), "source": source, "session_ids": [sid],
               "outputs": outputs, "audits": audits, "flags": [], "llm_model": (agent.get("model") or {})
               .get("static", {}).get("id")}
        self.runs[rid] = run
        return run

    def _live_graph(self, environment, deployment_id=None):
        if self.mode == "versions":
            v = next((v for v in self.versions.values() if v["is_live"] and v["environment"] == environment), None)
            if not v:
                raise ApiError(409, f"No live version in {environment}", "no_live_version")
            return v["nodes"], {"version_id": v["id"], "source": f"version:{v['id']}"}
        t = next((t for t in self.targets.values() if t["environment"] == environment), None)
        if not t:
            raise ApiError(400, f"No deployment target for {environment}", "invalid_environment")
        live = [d for d in t["deployments"] if d["traffic_split"] > 0]
        if deployment_id:
            live = [d for d in t["deployments"] if d["id"] == deployment_id]
            if not live:
                raise ApiError(404, "Deployment not found", "deployment_not_found")
        # CHOICE: traffic is split by a deterministic weighted draw from the fake's rng
        d = self.rng.choices(live, weights=[max(x["traffic_split"], 1) for x in live])[0]
        return self.commits[d["commit_id"]]["graph"]["nodes"], {
            "deployment_id": d["id"], "commit_id": d["commit_id"], "source": f"deployment:{d['id']}"}

    def simulate_call(self, environment="production", persona=None, deployment_id=None, inputs=None):
        """One live call against what is deployed (or live) in `environment`; returns the run."""
        self.tick(60)
        nodes, meta = self._live_graph(environment, deployment_id)
        if persona is None:
            name, persona = DEFAULT_PERSONAS[self._persona_i % len(DEFAULT_PERSONAS)]
            self._persona_i += 1
        conv = self._converse(nodes, persona, "", 20, "whole_run", inputs or {}, self.northstars,
                              "live", f"live{len(self.runs)}")
        src = meta.pop("source")
        return self._store_run(nodes, conv, environment, False, src, **meta)

    def h_trigger_run(self, pp, q, b):
        self._wf(pp["workflow_id"])
        payload = b.get("payload") or {}
        run = self.simulate_call(b.get("environment", "production"), payload.get("persona"),
                                 b.get("deployment_id"), payload)
        return 200, {"run_id": run["id"], "queued_run_ids": [], "status": "completed",
                     "message": "Run completed (fake runs synchronously)"}

    def h_list_runs(self, pp, q, b):
        self._wf(pp["workflow_id"])
        rows = list(self.runs.values())
        if q.get("status"):
            rows = [r for r in rows if r["status"] == q["status"]]
        if q.get("source"):
            rows = [r for r in rows if r["source"] == q["source"]]
        if q.get("annotation"):
            rows = [r for r in rows if r["annotation"] == q["annotation"]]
        if q.get("is_e2e_test"):
            rows = [r for r in rows if r["is_e2e_test"] == (q["is_e2e_test"] == "true")]
        rows = self._sorted(rows, q)
        chunk, pg = self._page(rows, q, camel=True)
        keys = ("id", "status", "org_id", "timestamp", "use_case_id", "version_id", "deployment_id", "commit_id",
                "execution_environment", "annotation", "completed_at", "input_tokens", "output_tokens",
                "is_e2e_test", "data")
        return 200, {"data": [{k: r[k] for k in keys} for r in chunk], "pagination": pg}

    def h_get_run(self, pp, q, b):
        r = self._run(pp["run_id"])
        return 200, {k: r[k] for k in ("id", "org_id", "workflow_id", "version_id", "deployment_id", "commit_id",
                                       "status", "annotation", "timestamp", "completed_at",
                                       "execution_environment", "is_e2e_test")}

    def h_run_sessions(self, pp, q, b):
        r = self._run(pp["run_id"])
        rows = [{"id": sid, "org_id": self.org_id, "use_case_id": self.wf["id"], "version_id": r["version_id"],
                 "deployment_id": r["deployment_id"], "commit_id": r["commit_id"], "run_id": r["id"],
                 "status": "completed", "type": "chat", "duration": 2 * len(self.sessions[sid]["messages"]),
                 "timestamp": r["timestamp"], "failure_reason": None, "llm_model": r["llm_model"],
                 "languages": ["en"]} for sid in r["session_ids"]]
        chunk, pg = self._page(self._sorted(rows, q), q)
        return 200, {"data": chunk, "pagination": pg}

    def h_session_messages(self, pp, q, b):
        s = self.sessions.get(pp["session_id"])
        if not s:
            raise ApiError(404, "Session not found", "session_not_found")
        rows = sorted(s["messages"], key=lambda m: m["turn_index"], reverse=q.get("sort") == "desc")
        chunk, pg = self._page(rows, q)
        return 200, {"data": chunk, "pagination": pg}

    def h_run_nodes(self, pp, q, b):
        r = self._run(pp["run_id"])
        outs = r["outputs"]
        if q.get("node_persistent_id"):
            outs = [o for o in outs if o["node_persistent_id"] == q["node_persistent_id"]]
        data = [{"output_id": o["id"], "run_id": r["id"], "node_id": o["node_id"],
                 "node_persistent_id": o["node_persistent_id"], "name": o["name"], "node_type": o["node_type"],
                 "status": "completed", "error": None, "timestamp": r["timestamp"]} for o in outs]
        if q.get("sort") == "desc":
            data.reverse()
        edges = [{"from_output_id": a["id"], "to_output_id": c["id"], "from_node_persistent_id":
                  a["node_persistent_id"], "to_node_persistent_id": c["node_persistent_id"],
                  "conditional_expr": None} for a, c in zip(r["outputs"], r["outputs"][1:])]
        return 200, {"data": data, "edges": edges}

    def h_run_output(self, pp, q, b):
        r = self._run(pp["run_id"])
        o = next((o for o in r["outputs"] if o["id"] == pp["output_id"]), None)
        if not o:
            raise ApiError(404, "Output not found", "output_not_found")
        return 200, {"data": {"id": o["id"], "run_id": r["id"], "node_id": o["node_id"],
                              "node_persistent_id": o["node_persistent_id"], "session_id": o["session_id"],
                              "chat_session_id": None, "event_id": None, "name": o["name"],
                              "node_type": o["node_type"], "data": o["data"], "error": None, "status": "completed",
                              "scope": "run", "is_multiple": False, "data_deleted": False, "input_tokens": 0,
                              "output_tokens": 0, "cached_input_tokens": 0, "input": o["input"],
                              "timestamp": r["timestamp"]}}

    def h_run_audits(self, pp, q, b):
        return 200, {"data": self._run(pp["run_id"])["audits"]}

    def h_run_flags(self, pp, q, b):
        r = self._run(pp["run_id"])
        chunk, pg = self._page(self._sorted(r["flags"], q, key="created_at"), q)
        return 200, {"data": chunk, "pagination": pg}

    def h_mark_run(self, pp, q, b):
        r = self._run(pp["run_id"])
        r["annotation"] = b["annotation"]
        out = {"message": "Run annotation updated", "annotation": b["annotation"]}
        if b["annotation"] in ("incorrect", "critical") and b.get("correction"):
            fid = self.uid()
            r["flags"].append({"id": fid, "status": "open", "priority": "high" if b["annotation"] == "critical"
                               else "medium", "type": "annotation", "correction": b["correction"],
                               "correction_reason": None, "created_by": None, "resolution_comment": None,
                               "created_at": self.ts(), "updated_at": self.ts()})
            out["issue_id"] = fid
        return 200, out

    # ----------------------------------------------------------- deployments
    def _target_body(self, t):
        latest = t["deployments"][-1] if t["deployments"] else None
        return {"id": t["id"], "environment": t["environment"], "branch_name": t["branch_name"],
                "head_commit_id": self._branch_by_name(t["branch_name"])["head_commit"],
                "active": [{"id": d["id"], "name": d["name"], "commit_id": d["commit_id"],
                            "traffic_split": d["traffic_split"], "is_control": d["id"] == t["main"]}
                           for d in t["deployments"] if d["traffic_split"] > 0],
                "latest": {"name": latest["name"], "commit_id": latest["commit_id"], "status": latest["status"]}
                if latest else None}

    def _branch_by_name(self, name):
        return next(b for b in self.branches.values() if b["name"] == name)

    def _create_deployment(self, t, br, force_publish=False):
        n = len(t["deployments"]) + 1
        checks = None if force_publish else self.deployment_checks
        d = {"id": self.uid(), "name": f"{t['environment']}-{n}", "commit_id": br["head_commit"],
             "branch_name": br["name"], "traffic_split": 0, "status": "published", "status_reason": None,
             "checks_left": 0, "checks_result": None}
        if checks:
            d.update(status="checks_in_progress", checks_result=checks[0], checks_left=checks[1])
        t["deployments"].append(d)
        if d["status"] == "published":
            self._make_main(t, d)
        return d

    @staticmethod
    def _make_main(t, d):
        for x in t["deployments"]:
            x["traffic_split"] = 0
        d["traffic_split"], t["main"] = 100, d["id"]

    def _tick_checks(self, t):
        d = t["deployments"][-1]
        if d["status"] == "checks_in_progress":
            d["checks_left"] -= 1
            if d["checks_left"] <= 0:
                if d["checks_result"] == "pass":
                    d["status"] = "published"
                    self._make_main(t, d)
                else:
                    d["status"], d["status_reason"] = "checks_failed", "Deployment checks failed (fake)"

    def _checks_running(self, t):
        return bool(t["deployments"]) and t["deployments"][-1]["status"] == "checks_in_progress"

    def h_list_targets(self, pp, q, b):
        self._wf(pp["workflow_id"])
        return 200, {"targets": [self._target_body(t) for t in self.targets.values()]}

    def h_deploy_access(self, pp, q, b):
        self._target(pp)
        return 200, {"can_deploy": True, "window": None}

    def h_list_deployments(self, pp, q, b):
        t = self._target(pp)
        keys = ("id", "name", "commit_id", "branch_name", "traffic_split", "status", "status_reason")
        return 200, {"deployments": [{k: d[k] for k in keys} for d in reversed(t["deployments"])]}

    def h_deploy(self, pp, q, b):
        t = self._target(pp)
        if self._checks_running(t):
            raise ApiError(409, "The target's deployment checks are still running", "checks_in_progress")
        br = self._branch(b["branch_id"]) if b.get("branch_id") else self._branch_by_name(t["branch_name"])
        if not br["head_commit"]:
            raise ApiError(409, "Branch has no committed HEAD", "no_head_commit")
        d = self._create_deployment(t, br)
        warnings = [] if br["name"] == t["branch_name"] else [
            f"Deployed branch '{br['name']}' instead of the target branch '{t['branch_name']}'"]
        return 201, {"id": d["id"], "name": d["name"], "commit_id": d["commit_id"], "warnings": warnings,
                     "status": d["status"]}

    def h_latest_deployment(self, pp, q, b):
        t = self._target(pp)
        self._tick_checks(t)  # CHOICE: each poll of latest advances checks by one step
        d = t["deployments"][-1]
        return 200, {"deployment": {k: d[k] for k in ("id", "name", "commit_id", "status")}}

    def h_traffic_split(self, pp, q, b):
        t = self._target(pp)
        if self._checks_running(t):
            raise ApiError(409, "The target's deployment checks are still running", "checks_in_progress")
        by_id = {d["id"]: d for d in t["deployments"]}
        for e in b["entries"]:
            d = by_id.get(e["deployment_id"])
            if not d or d["status"] != "published":
                raise ApiError(400, f"Deployment {e['deployment_id']} is not a published deployment of this target",
                               "invalid_deployment")
        if sum(e["traffic_split"] for e in b["entries"]) != 100:
            raise ApiError(400, "Shares must total 100", "invalid_split")
        if b["main_deployment_id"] not in [e["deployment_id"] for e in b["entries"]]:
            raise ApiError(400, "main_deployment_id must be one of the entries", "invalid_main")
        historical = [e["deployment_id"] for e in b["entries"] if by_id[e["deployment_id"]]["traffic_split"] == 0]
        warnings = [f"Deployment {h} is historical; its commit differs from the live one" for h in historical]
        out = {"entries": b["entries"], "main_deployment_id": b["main_deployment_id"], "warnings": warnings}
        # CHOICE: routing traffic to a historical (inactive) deployment is the compatibility warning
        if warnings and self.traffic_warnings and not b.get("acknowledge_warnings"):
            out["requires_confirmation"] = True
            return 200, out
        for d in t["deployments"]:
            d["traffic_split"] = 0
        for e in b["entries"]:
            by_id[e["deployment_id"]]["traffic_split"] = e["traffic_split"]
        t["main"] = b["main_deployment_id"]
        out["requires_confirmation"] = False
        return 200, out

    # -------------------------------------------------------------- versions
    def _new_version(self, number, nodes, engine, source=None):
        vid = self.uid()
        vn = {}
        for n in nodes.values():  # CHOICE: each version has its own node ids; persistent_id is shared
            c = copy.deepcopy(n)
            c["id"] = self.uid()
            vn[c["id"]] = c
        v = {"id": vid, "name": f"Version {number}", "slug": f"v{number}", "version_number": number,
             "is_published": False, "is_live": False, "environment": None, "published_at": None,
             "timestamp": self.ts(), "locked": False, "engine": engine, "nodes": vn, "source_version_id": source}
        self.versions[vid] = v
        return v

    def _version_node_body(self, n, v):
        return self._node_body(n) | {"version_id": v["id"], "workflow_id": self.wf["id"]}

    def h_list_versions(self, pp, q, b):
        self._wf(pp["workflow_id"])
        rows = sorted(self.versions.values(), key=lambda v: v["version_number"], reverse=q.get("sort") != "asc")
        if q.get("search"):
            rows = [v for v in rows if q["search"] in v["name"] or q["search"] == str(v["version_number"])]
        chunk, pg = self._page([self._version_summary(v) for v in rows], q)
        return 200, {"data": chunk, "pagination": pg}

    def h_get_version(self, pp, q, b):
        v = self._version(pp["version_id"])
        counts = {}
        for n in v["nodes"].values():
            counts[n["type"]] = counts.get(n["type"], 0) + 1
        return 200, self._version_summary(v) | {"workflow_slug": self.wf["slug"], "node_count": len(v["nodes"]),
                                                "node_counts_by_type": counts, "events": [], "changelog": []}

    def h_version_nodes(self, pp, q, b):
        v = self._version(pp["version_id"])
        return 200, {"data": [self._version_node_body(n, v) for n in v["nodes"].values()]}

    def h_put_version_node(self, pp, q, b):
        v = self._version(pp["version_id"])
        n = v["nodes"].get(pp["node_id"])
        if not n:
            raise ApiError(404, "Node not found in this version", "node_not_found")
        if v["locked"]:  # CHOICE: editing a locked version is 409
            raise ApiError(409, "Version is locked; fork it to edit", "version_locked")
        if b["type"] != n["type"]:
            raise ApiError(400, f"type '{b['type']}' does not match node type '{n['type']}'", "type_mismatch")
        if "name" in b:
            n["name"] = b["name"]
        if n["type"] == "prompt":
            self._apply_prompt_update(n, {k: b[k] for k in ("prompt_md", "initial_message", "model",
                                                            "initial_message_uninterruptible") if k in b})
        return 200, {"data": self._version_node_body(n, v)}

    def h_fork_version(self, pp, q, b):
        src = self._version(pp["version_id"])
        num = max(v["version_number"] for v in self.versions.values()) + 1
        nv = self._new_version(num, {n["persistent_id"]: n for n in src["nodes"].values()}, src["engine"], src["id"])
        if (b or {}).get("name"):
            nv["name"] = b["name"]
        warnings = ["Engine v2 fork: cannot be published through the public API"] if src["engine"] == "v2" else []
        return 201, self._version_summary(nv) | {"workflow_slug": self.wf["slug"], "source_version_id": src["id"],
                                                 "warnings": warnings}

    def h_publish_version(self, pp, q, b):
        v = self._version(pp["version_id"])
        if v["engine"] == "v2":
            raise ApiError(400, "Workflow engine v2 versions cannot be published through the public API",
                           "engine_v2_publish_unsupported")  # CHOICE: status 400
        env = b.get("environment", "production")
        live = next((x for x in self.versions.values() if x["is_live"] and x["environment"] == env), None)
        if live and live["id"] != v["id"]:
            if b.get("unpublish_version_id"):
                if b["unpublish_version_id"] != live["id"]:
                    raise ApiError(400, "unpublish_version_id is not the live version", "invalid_unpublish_version")
            elif not b.get("force"):
                raise ApiError(409, "A live version exists: pass unpublish_version_id or force: true",
                               "live_version_exists")
            live.update(is_live=False, is_published=False)
        v.update(is_published=True, is_live=True, environment=env, published_at=self.ts(), locked=True)
        return 200, {"id": v["id"], "is_published": True, "is_live": True, "environment": env,
                     "missing_variables": [], "test_errors": []}

    def h_lock_version(self, pp, q, b):
        v = self._version(pp["version_id"])
        v["locked"] = True
        return 200, {"id": v["id"], "is_published": v["is_published"], "is_live": v["is_live"]}

    def h_unlock_version(self, pp, q, b):
        v = self._version(pp["version_id"])
        if v["is_live"]:
            raise ApiError(400, "A live version cannot be unlocked; unpublish it instead", "version_live")
        v["locked"] = False
        return 200, {"id": v["id"], "is_published": v["is_published"], "is_live": v["is_live"]}

    def _v_scenario(self, sid):
        for (bid, spid), s in self.scenarios.items():
            if bid is None and sid in (s["id"], spid):
                return s
        raise ApiError(404, "E2E scenario not found", "scenario_not_found")

    def h_v_create_scenario(self, pp, q, b):
        if b["targetUseCaseId"] != self.wf["id"]:
            raise ApiError(400, "targetUseCaseId is not this workflow", "invalid_use_case")
        s = self._scenario_from_body(b)
        s["suite_id"] = None
        self.scenarios[(None, s["persistent_id"])] = s
        return 201, {"scenario": s}

    def h_v_run_scenario(self, pp, q, b):
        s = self._v_scenario(pp["scenario_id"])
        v = self._version(b["versionId"])
        er = self._execute_e2e(s, v["nodes"], b, version=v, source=f"version:{v['id']}")
        return 202, {"scenarioRunId": er["id"], "workflowId": self.wf["id"]}

    def h_v_list_scenario_runs(self, pp, q, b):
        s = self._v_scenario(pp["scenario_id"])
        return 200, {"runs": self._scenario_runs(s["persistent_id"], q)}

    def h_adversarial_messages(self, pp, q, b):
        rid = pp["run_id"]  # CHOICE: accepts the scenario run id or its target run id
        er = self.e2e_runs.get(rid) or next((e for e in self.e2e_runs.values() if e["target_run_id"] == rid), None)
        if not er:
            raise ApiError(404, "Adversarial test run not found", "run_not_found")
        return 200, {"messages": [{"type": "new_message", "message": {"role": m["role"], "content": m["content"]}}
                                  for m in er["messages"]]}
