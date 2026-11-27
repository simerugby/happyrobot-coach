"""HRAdapter over the HappyRobot v2 API (CONTRACT.md "HappyRobot adapter", R20).

detect(transport, workflow_id=None, **kw) -> BranchesAdapter | VersionsAdapter, in R20's order.
Each R20 trap has one named handler in HANDLERS; `disable=(name, ...)` switches one off (tests only).
Slots are branch ids (branches) or version ids (versions); "main" names the production one.
Handles are "e2e|<slot>|<scenario persistent_id>|<scenario run id>": stateless, so a resumed loop can poll.

Run outcome (REVIEW-FINDINGS #2 #20 #27): result_state is the platform's grade (failed and audit_failed are
outcomes); a run is env_error only when it carries an error_code, was cancelled, or has no agent turn. An
error_code or a cancel ends a run even while result_state still reads waiting.
Config from the environment: HAPPYROBOT_WORKFLOW_ID (which workflow; several visible and none named is
refused), HAPPYROBOT_SOURCE_RUN_ID (sent as sourceRunId on every scenario; the probe finds one when the
agent's variables render blank).
D8: a run POST or publish whose reply is lost is read back, never repeated blind; promote waits for this
adapter's live runs and refuses while any is live; cancel() reads each run's state back.
"""
import copy
import datetime as _dt
import os
import threading
import time

from .. import contracts
from ..contracts import Conflict, HRError, Mismatch, RateLimited, Refused, Transient
from . import subset

HANDLERS = (
    "conflict_409",           # 409 on operations: refresh counters once, then Conflict
    "pagination",             # camelCase pages, snake_case pages, cursor, limit-only
    "list_and_match",         # no GET-by-id for an e2e run: list and match on id
    "northstars",             # scenario runs refuse a prompt without enabled northstars; forks have none
    "max_messages",           # maxAdversaryMessages defaults to 8: always send the cap
    "business_hours",         # respectBusinessHours defaults to true: always send false
    "engine_v2",              # engine v2 versions cannot be published by API: human_step
    "checks_in_progress",     # a deploy may wait on checks, which block deploys and traffic changes
    "requires_confirmation",  # traffic split onto a historical deployment needs acknowledge_warnings
    "fork_working_changes",   # fork copies the committed graph only: carry working changes over
    "retry_after",            # 429: wait Retry-After, retry
)
TERMINAL_WAIT = ("waiting", "generating", None)
CANCELED = ("canceled", "cancelled")
SALE = ("sale", "success", "sold", "booked", "closed", "won")
AUTH = (401, 403)
CHECKS_MAX_POLLS = 450      # deployment checks: 15 min at the 2 s poll interval (#34)
LIVE_WAIT_POLLS = 150       # promote waits up to 5 min at 2 s for this adapter's live runs (D8)


class HttpError(Conflict):
    """A 409 the adapter did not resolve: it stays inside the frozen error set as a Conflict."""

    def __init__(self, status, body, key):
        self.status, self.body, self.key = status, body if isinstance(body, dict) else {}, key
        super().__init__(f"{status} {key}: {self.body.get('message') or self.body.get('error')}")


def _iso(v):
    if not v:
        return None
    try:
        t = _dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    return t.astimezone(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


class _Base:
    mode = None

    def __init__(self, transport, workflow_id=None, *, sleep=time.sleep, disable=(), page_size=100,
                 poll_interval=2.0, max_polls=120, max_retries=3, environment="production",
                 test_environment="development", hash_fn=None, compile_fn=None, source_run_id=None,
                 checks_max_polls=CHECKS_MAX_POLLS, live_wait_polls=LIVE_WAIT_POLLS):
        unknown = set(disable) - set(HANDLERS)
        if unknown:
            raise ValueError(f"unknown handlers: {sorted(unknown)}")
        self.t, self.sleep, self.disabled = transport, sleep, frozenset(disable)
        self.page_size, self.poll_interval, self.max_polls = page_size, poll_interval, max_polls
        self.max_retries, self.environment, self.test_environment = max_retries, environment, test_environment
        self.hash_fn = hash_fn or contracts.canonical_hash
        self.compile_fn = compile_fn
        self._wf_hint, self._ctx = workflow_id or os.environ.get("HAPPYROBOT_WORKFLOW_ID") or None, None
        self.source_run_id = source_run_id or os.environ.get("HAPPYROBOT_SOURCE_RUN_ID") or None
        self.checks_max_polls, self.live_wait_polls = checks_max_polls, live_wait_polls
        self._names, self._dirty, self._hash_at = {}, set(), {}
        self._bodies, self._caps, self._cases, self._frozen_ns = {}, {}, {}, None
        self._known, self._unsure, self._inflight, self._lock = {}, set(), set(), threading.Lock()

    def on(self, name):
        return name not in self.disabled

    # ------------------------------------------------------------ HTTP with the shared traps
    def call(self, method, path, params=None, body=None):
        key = subset.op_key(method, path) or f"{method} {path}"
        tries5 = 0
        for attempt in range(self.max_retries + 1):
            status, headers, js = self.t.request(method, path, params=params, body=body)
            if 200 <= status < 300:
                return js
            if status == 429:
                h = {k.lower(): v for k, v in (headers or {}).items()}
                ra = h.get("retry-after") or ((js or {}).get("details") or {}).get("retry_after") or 1
                try:
                    ra = float(ra)
                except (TypeError, ValueError):
                    ra = 1.0
                if not self.on("retry_after") or attempt >= self.max_retries:
                    raise RateLimited(ra, f"{key}: rate limited")
                self.sleep(ra)
                continue
            if status >= 500:
                if method.upper() == "GET" and tries5 < 2:
                    tries5 += 1
                    self.sleep(2.0 ** tries5)
                    continue
                raise Transient(f"{status} {key}")
            if status == 409:
                raise HttpError(status, js, key)
            err = HttpError(status, js, key)
            r = Refused(str(err))
            r.status, r.body = status, err.body
            raise r
        raise Transient(f"{key}: retries exhausted")

    def _refused(self, e):
        r = Refused(str(e))
        r.status, r.body = getattr(e, "status", None), getattr(e, "body", {})
        return r

    # ------------------------------------------------------------ the four pagination shapes
    def pages(self, path, params=None, shape="snake", items="data"):
        """camel | snake: page/page_size with a pagination object; cursor: next_cursor; limit: one call."""
        params = dict(params or {})
        if shape == "limit":
            if self.on("pagination"):
                params["limit"] = 100  # the max; newest first, there is no next page
            return list((self.call("GET", path, params) or {}).get(items) or [])
        out, page, cursor = [], 1, None
        for _ in range(1000):
            q = dict(params)
            if shape == "cursor":
                if cursor:
                    q["cursor"] = cursor
            else:
                q.update(page=page, page_size=self.page_size)
            js = self.call("GET", path, q) or {}
            out += js.get(items) or []
            if not self.on("pagination"):
                return out
            if shape == "cursor":
                cursor = js.get("next_cursor")
                if not cursor:
                    return out
            else:
                pg = js.get("pagination") or {}
                more = pg.get("hasNextPage") if shape == "camel" else pg.get("has_next_page")
                if not more:
                    return out
                page += 1
        return out

    # ------------------------------------------------------------ shared helpers
    def _snapshot(self, slot, node, counters):
        plate = node.get("prompt")
        paras = subset.clean_plate(plate) if isinstance(plate, list) else subset.md_plate(node.get("prompt_md"))
        im = node.get("initial_message")
        snap = {"slot": slot, "paragraphs": paras, "prompt_md": node.get("prompt_md") or subset.plate_md(paras),
                "initial_message": subset.plate_md(im) if im is not None else None,
                "model": node.get("model") or "unknown", "counters": {k: int(v) for k, v in (counters or {}).items()},
                "prompt_hash": self.hash_fn(paras)}
        return contracts.validate("Snapshot", snap)

    def _check_plate(self, slot, paragraphs, initial_message):
        errs = contracts.errors("Snapshot", {"slot": slot, "paragraphs": paragraphs, "prompt_md": "",
                                             "initial_message": initial_message, "model": "x", "counters": {},
                                             "prompt_hash": ""})
        if errs:
            raise Refused(f"invalid Plate: {errs[:3]}")

    def _read_back(self, slot, paragraphs, initial_message):
        snap = self.read_agent(slot)
        if subset.plate_md(snap["paragraphs"]) != subset.plate_md(paragraphs) or (
                initial_message is not None and snap["initial_message"] != initial_message):
            raise Mismatch(f"read-back of {slot} differs from what was written")
        return snap

    def _scenario_body(self, world, cap, grading, slot):
        name = f"{world['world_id']}@{cap}"
        if self.compile_fn:  # the adapter owns the ids the compiler cannot know
            body = dict(self.compile_fn(world, cap, grading))
            body.update(name=name, targetAgentNodePersistentId=self._ctx_get()["agent_pid"],
                        targetEnvironment=self.test_environment, gradingScope=self._grading(slot, grading))
        else:
            persona = world["persona"] if isinstance(world["persona"], str) else contracts.canonical_json(world["persona"])
            body = {"targetAgentNodePersistentId": self._ctx_get()["agent_pid"], "mode": "agent_isolated",
                    "seeds": [], "targetEnvironment": self.test_environment, "name": name,
                    "adversarialPrompt": persona, "openingMessage": world.get("opening") or "",
                    "timeoutSeconds": 600, "gradingScope": self._grading(slot, grading)}
        body.pop("maxAdversaryMessages", None)
        body.pop("respectBusinessHours", None)
        if self.source_run_id:
            body["sourceRunId"] = self.source_run_id
        if self.on("max_messages"):
            body["maxAdversaryMessages"] = int(cap)
        if self.on("business_hours"):
            body["respectBusinessHours"] = False
        return body

    def _grading(self, slot, grading):
        if grading is None:
            return {"mode": "all"}
        if isinstance(grading, dict):
            return grading
        names = set(grading)
        ids = [n.get("persistent_id") or n["id"] for n in self._northstars(slot)
               if names & {n["name"], n.get("persistent_id"), n["id"]}]
        return {"mode": "selected", "northstar_persistent_ids": ids}

    def _run_body(self, inputs):
        b = {"adversarialInputs": dict(inputs or {})}
        if self.on("business_hours"):
            b["respectBusinessHours"] = False
        return b

    def _ensure_northstars(self, slot):
        """Recreate the frozen northstar set on a slot that has none enabled (no contradiction create)."""
        if not self.on("northstars"):
            return []
        have = [n for n in self._northstars(slot) if n.get("enabled", True)]
        if have:
            return have
        frozen = self._frozen()
        if not frozen:  # #28: generate once, wait for it, freeze it; every later fork recreates this set
            self.call("POST", self._ns_path(slot) + "/generate", body=self._generate_body(slot))
            for _ in range(self.max_polls):
                got = [n for n in self._northstars(slot) if n.get("enabled", True)]
                if got:
                    self._frozen_ns = got
                    return got
                self.sleep(self.poll_interval)
            raise Transient(f"northstar generation on {slot} produced none in {self.max_polls} polls")
        for n in frozen:
            body = {"name": n["name"], "description": n.get("description") or
                    [{"type": "paragraph", "children": [{"text": n["name"]}]}],
                    "category": n["category"] if n.get("category") in ("notes", "style", "tool", "sequential")
                    else "notes"}
            if n.get("priority") in ("low", "medium", "high"):
                body["priority"] = n["priority"]
            self.call("POST", self._ns_path(slot), body=dict(body, **self._ns_extra(slot)))
        return self._northstars(slot)

    def _generate_body(self, slot):
        return None

    def _ns_extra(self, slot):
        return {}

    def _frozen(self):
        if self._frozen_ns is None:
            self._frozen_ns = [n for n in self._northstars(self._main_slot()) if n.get("enabled", True)]
        return self._frozen_ns

    def _northstars(self, slot):
        try:
            return list((self.call("GET", self._ns_path(slot)) or {}).get("data") or [])
        except Refused as e:
            if getattr(e, "status", None) == 404:
                return []
            raise

    def _handle(self, slot, pid, run_id):
        return f"e2e|{slot}|{pid}|{run_id}"

    @staticmethod
    def _parse(handle):
        parts = handle.split("|")
        if len(parts) != 4 or parts[0] != "e2e":
            raise Refused(f"not an e2e handle: {handle!r}")
        return parts[1], parts[2], parts[3]

    def _match(self, rows, run_id):
        if not self.on("list_and_match"):
            return rows[0] if rows else None
        return next((r for r in rows if r.get("id") == run_id), None)

    @staticmethod
    def _env_failed(row):
        """An infrastructure end (#2, #20): an error_code or a cancel. A result_state grade never is."""
        return bool(row.get("error_code")) or str(row.get("status") or "").lower() in CANCELED

    def _status(self, handle, row):
        rs = (row or {}).get("result_state")
        terminal = row is not None and (rs not in TERMINAL_WAIT or self._env_failed(row))
        if terminal:
            with self._lock:
                self._inflight.discard(handle)
        err = None
        if row is None:
            err = "not_listed"
        elif row.get("error_code") or row.get("error_message"):
            err = " ".join(str(x) for x in (row.get("error_code"), row.get("error_message")) if x)
        elif self._env_failed(row):
            err = "canceled"
        return {"handle": handle, "terminal": terminal, "result_state": rs,
                "target_run_id": (row or {}).get("target_run_id"), "error": err}

    def poll(self, slot, handles):
        out, cache, sid = [], {}, self._slot(slot)  # "main" or a name resolves to the id inside handles
        for h in handles:
            hs, pid, rid = self._parse(h)
            if hs != sid:
                out.append({"handle": h, "terminal": True, "result_state": "failed", "target_run_id": None,
                            "error": "handle is not on this slot"})
                continue
            if pid not in cache:
                cache[pid] = self.pages(self._runs_path(slot, pid), shape="limit", items="runs")
            out.append(self._status(h, self._match(cache[pid], rid)))
        return out

    def fetch(self, handle):
        slot, pid, rid = self._parse(handle)
        row = self._match(self.pages(self._runs_path(slot, pid), shape="limit", items="runs"), rid)
        st = self._status(handle, row)
        if not st["terminal"]:
            raise Transient(f"run {handle} is not terminal yet ({st['result_state']})")
        target = row.get("target_run_id")
        turns, outputs = [], {}
        if target:
            for s in self.pages(f"/runs/{target}/sessions", {"sort": "asc"}):
                for m in self.pages(f"/sessions/{s['id']}/messages", {"sort": "asc"}):
                    role = {"assistant": "agent", "user": "buyer"}.get(m.get("role"))
                    if role:
                        turns.append({"i": len(turns), "role": role, "text": m.get("content") or "",
                                      "tool_calls": list(m.get("tool_calls") or []), "message_id": m.get("id")})
            if not turns:
                turns = self._fallback_turns(target)
            outputs = self._outputs(target)
        n_agent = sum(t["role"] == "agent" for t in turns)
        failed = self._env_failed(row) or n_agent == 0  # #2, #27: a grade is an outcome; no agent turn is not
        cap = self._cap(slot, pid)
        n_buyer = sum(t["role"] == "buyer" for t in turns)
        if failed:
            ended = "error"
        elif str(outputs.get("outcome", "")).lower() in SALE:
            ended = "buyer_accept"
        elif cap and n_buyer >= cap:
            ended = "cap"
        else:
            ended = "buyer_walk"
        t0 = _iso(row.get("started_at") or row.get("created_at")) or _now()
        t1 = _iso(row.get("completed_at") or row.get("updated_at")) or t0
        if t1 < t0:
            t1 = t0
        rec = {"req_id": handle, "status": "env_error" if failed else "ok", "turns": turns, "ended_by": ended,
               "platform": {"handle": handle, "target_run_id": target, "result_state": row.get("result_state"),
                            "audit_remarks": list(row.get("audit_remarks") or []), "outputs": outputs,
                            "credits": self._credits(target) if target else None},
               "t0": t0, "t1": t1}
        return contracts.validate("RunRecord", rec)

    def _fallback_turns(self, target):
        return []

    def _credits(self, run_id):
        """total_credits of one run (GET /billing/usage/runs/{run_id}); None when billing is not readable."""
        try:
            v = (self.call("GET", f"/billing/usage/runs/{run_id}") or {}).get("total_credits")
        except (HRError, AttributeError):  # #23: an extra never crashes a fetch
            return None
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    def _experiment_active(self):
        """An active experiment on this environment (GET /workflows/{id}/experiments?status=active)."""
        try:
            rows = self.pages(f"/workflows/{self._ctx_get()['workflow_id']}/experiments", {"status": "active"})
        except Refused as e:
            if getattr(e, "status", None) in (403, 404):
                return False
            raise
        return any(r.get("status") == "active" and r.get("environment", self.environment) == self.environment
                   for r in rows)

    def _node_data(self, run_id, want):
        """Merged output data of the run's nodes for which want(node) holds. #23: an unreadable node list or
        output (4xx other than 401, or a missing output_id) is skipped; a Transient propagates, so the fetch
        is retried instead of scoring a run without its outputs."""
        out = {}
        try:
            nodes = (self.call("GET", f"/runs/{run_id}/nodes") or {}).get("data") or []
        except (Refused, Conflict) as e:
            if getattr(e, "status", None) == 401:
                raise
            return out
        for n in nodes:
            if not want(n) or not n.get("output_id"):
                continue
            try:
                d = (self.call("GET", f"/runs/{run_id}/outputs/{n['output_id']}") or {}).get("data") or {}
            except (Refused, Conflict) as e:
                if getattr(e, "status", None) == 401:
                    raise
                continue
            if isinstance(d, dict) and isinstance(d.get("data"), dict):
                out.update(d["data"])
        return out

    def _outputs(self, run_id):
        pid = self._ctx_get()["prompt_pid"]
        return self._node_data(run_id, lambda n: n.get("node_persistent_id") == pid or n.get("node_type") == "prompt")

    def run_variables(self, run_id):
        """The workflow variables a run's non-prompt nodes produced (trigger and context data): the probe
        checks the agent's variable chips against them (#24)."""
        pid = self._ctx_get()["prompt_pid"]
        return self._node_data(run_id, lambda n: n.get("node_persistent_id") != pid and n.get("node_type") != "prompt")

    def run_state(self, run_id):
        """GET /runs/{run_id} status, or None when it cannot be read."""
        try:
            return (self.call("GET", f"/runs/{run_id}") or {}).get("status")
        except (Refused, Conflict, Transient):
            return None

    # ------------------------------------------------------------ starting, live runs, cancel (#30, D8)
    def _list_ids(self, runs_path):
        return [r.get("id") for r in self.pages(runs_path, shape="limit", items="runs") if r.get("id")]

    def _adopt_new(self, pid, runs_path):
        """The newest run on the scenario this adapter has not seen, or None; every listed id becomes seen."""
        ids = self._list_ids(runs_path)
        known = self._known.setdefault(pid, set())
        new = next((i for i in ids if i not in known), None)  # the list is newest first
        known.update(ids)
        return new

    def _start_run(self, pid, runs_path, post):
        """POST a scenario run once. A POST whose reply is lost (Transient) is adopted from the run list when
        it created a run, so a retry never makes a second run (#30)."""
        if pid not in self._known:
            self._known[pid] = set(self._list_ids(runs_path))
        elif pid in self._unsure:  # an earlier POST's fate is unknown: adopt its run before posting again
            new = self._adopt_new(pid, runs_path)
            self._unsure.discard(pid)
            if new:
                return new
        try:
            rid = post()["scenarioRunId"]
        except Transient:
            self._unsure.add(pid)
            new = self._adopt_new(pid, runs_path)
            self._unsure.discard(pid)
            if new:
                return new
            raise
        self._known[pid].add(rid)
        return rid

    def _track(self, handle):
        with self._lock:
            self._inflight.add(handle)
        return handle

    def live_runs(self):
        """This adapter's started runs that are not yet terminal (re-polled now)."""
        with self._lock:
            live = sorted(self._inflight)
        by_slot = {}
        for h in live:
            by_slot.setdefault(self._parse(h)[0], []).append(h)
        out = []
        for sid, hs in by_slot.items():
            out += [st["handle"] for st in self.poll(sid, hs) if not st["terminal"]]
        return out

    def _no_live_runs(self, what):
        """D8: never publish while a run is live. Wait up to live_wait_polls, then refuse."""
        for i in range(self.live_wait_polls + 1):
            live = self.live_runs()
            if not live:
                return
            if i < self.live_wait_polls:
                self.sleep(self.poll_interval)
        raise Refused(f"{what} refused: {len(live)} run(s) still live ({', '.join(live[:3])}); "
                      f"next: wait for them to finish or adapter.cancel(handles), then {what} again")

    def cancel(self, handles):
        """Cancel runs and read each one's state back (D8: a cancel answered 502 at HackSpain, so the reply
        alone proves nothing). -> [{handle, sent, state, canceled}]; canceled means the read-back shows
        the run ended."""
        out = []
        for h in handles:
            sid, pid, rid = self._parse(h)
            row = self._match(self.pages(self._runs_path(sid, pid), shape="limit", items="runs"), rid)
            target = (row or {}).get("target_run_id")
            sent = None
            if target:
                try:
                    sent = (self.call("POST", f"/runs/{target}/cancel") or {}).get("status") or "ok"
                except (Transient, Refused, Conflict) as e:
                    if getattr(e, "status", None) in AUTH:
                        raise
                    sent = f"error: {e}"
            state = self.run_state(target) if target else None
            st = self.poll(sid, [h])[0]
            ended = str(state or "").lower() in CANCELED + ("failed", "completed", "succeeded", "skipped")
            out.append({"handle": h, "sent": sent, "state": state, "canceled": bool(ended or st["terminal"])})
        return out

    def _cap(self, slot, pid):
        if pid in self._caps:
            return self._caps[pid]
        return None

    def list_runs(self, status=None, source=None):
        """Workflow runs, every page (camelCase pagination)."""
        p = {k: v for k, v in (("status", status), ("source", source)) if v}
        return self.pages(f"/workflows/{self._ctx_get()['workflow_id']}/runs", p, shape="camel")

    def run_case(self, slot, case_pid, repetitions):
        c = self._cases.get(case_pid)
        if c is None:
            raise Refused(f"unknown case {case_pid!r}")
        eid = self._case_on(slot, case_pid, c)
        js = self.call("POST", self._eval_run_path(slot, eid), body=self._eval_run_body(slot, repetitions))
        ids = list(js.get("run_ids") or [js.get("run_id")])
        for _ in range(self.max_polls):
            rows = self.pages(self._eval_runs_path(slot, eid), shape="limit", items="runs")
            got = [next((r for r in rows if r.get("id") == i), None) for i in ids]
            if all(g is not None and g.get("passed") is not None for g in got):
                return [{"passed": bool(g["passed"]), "output_messages": list(g.get("output_messages") or []),
                         "judge_reasoning": g.get("judge_reasoning") or ""} for g in got]
            self.sleep(self.poll_interval)
        raise Transient(f"custom eval {eid} did not finish")

    def describe(self):
        c = self._ctx_get()
        return {"mode": self.mode, "engine": c["engine"], "cluster": getattr(self.t, "cluster", "unknown"),
                "workflow_id": c["workflow_id"], "prompt_pid": c["prompt_pid"], "agent_pid": c["agent_pid"],
                "northstars": [n.get("persistent_id") or n["id"] for n in self._frozen()], "tools": c["tools"],
                "outputs": c["outputs"], "spec_hash": subset.spec_hash()}

    def _workflow(self):
        if self._wf_hint:
            return self.call("GET", f"/workflows/{self._wf_hint}")
        rows = self.pages("/workflows/")
        if not rows:
            raise Refused("this key sees no workflow")
        if len(rows) > 1:  # #21: never guess which workflow is the agent
            names = ", ".join(f"{r.get('id')} ({r.get('name')})" for r in rows[:5])
            raise Refused(f"this key sees {len(rows)} workflows: {names}; "
                          f"next: export HAPPYROBOT_WORKFLOW_ID=<id> and re-run")
        return self.call("GET", f"/workflows/{rows[0]['id']}")

    def _recent_outputs(self, wid):
        js = self.call("GET", f"/workflows/{wid}/runs", {"status": "completed", "page": 1, "page_size": 1}) or {}
        rows = js.get("data") or []
        return sorted(rows[0].get("data") or {}) if rows else []


# ====================================================================== branches
class BranchesAdapter(_Base):
    mode = "branches"

    def _ctx_get(self):
        if self._ctx:
            return self._ctx
        wf = self._workflow()
        target = next((t for t in wf.get("deployment_targets") or [] if t.get("environment") == self.environment),
                      None)
        if not target:
            raise Refused(f"no deployment target for {self.environment}")
        branches = self.call("GET", f"/workflows/{wf['id']}/branches") or []
        main = next((b for b in branches if b.get("name") == target["branch_name"]), None)
        if not main:
            raise Refused(f"no branch named {target['branch_name']!r} for {self.environment}")
        g = self.call("GET", f"/branches/{main['id']}")
        prompt = next(n for n in g["nodes"] if n.get("type") == "prompt")
        self._ctx = {"workflow_id": wf["id"], "target_id": target["id"], "main": main["id"],
                     "prompt_pid": prompt["persistent_id"], "agent_pid": prompt["persistent_id"],
                     "engine": "v2" if g.get("workflow_version") == 2 else "v3",
                     "tools": sorted(n.get("name", "") for n in g["nodes"] if n.get("type") == "tool"),
                     "outputs": self._recent_outputs(wf["id"])}
        self._names[main["name"]] = main["id"]
        return self._ctx

    def _main_slot(self):
        return self._ctx_get()["main"]

    def _slot(self, slot):
        c = self._ctx_get()
        return c["main"] if slot == "main" else self._names.get(slot, slot)

    def _ns_path(self, slot):
        return f"/branches/{self._slot(slot)}/nodes/{self._ctx_get()['prompt_pid']}/northstars"

    def _runs_path(self, slot, pid):
        return f"/branches/{self._slot(slot)}/e2e-scenarios/{pid}/runs"

    def read_agent(self, slot):
        bid = self._slot(slot)
        g = self.call("GET", f"/branches/{bid}")
        node = next(n for n in g["nodes"] if n.get("persistent_id") == self._ctx_get()["prompt_pid"])
        return self._snapshot(bid, node, g.get("node_counters"))

    def make_slot(self, name, base):
        c = self._ctx_get()
        bid = self._slot(base)
        existing = next((b for b in self.call("GET", f"/workflows/{c['workflow_id']}/branches") or []
                         if b["name"] == name), None)
        if existing:
            self._names[name] = existing["id"]
            return existing["id"]
        base_snap = self.read_agent(bid)
        js = self.call("POST", f"/branches/{bid}/fork", body={"name": name})
        new = js["id"]
        self._names[name] = new
        if self.on("fork_working_changes"):
            got = self.read_agent(new)
            if got["prompt_hash"] != base_snap["prompt_hash"] or got["initial_message"] != base_snap["initial_message"]:
                self.write_prompt(new, base_snap["paragraphs"], base_snap["initial_message"])
        self._ensure_northstars(new)
        return new

    def write_prompt(self, slot, paragraphs, initial_message=None):
        bid = self._slot(slot)
        self._check_plate(bid, paragraphs, initial_message)
        pid = self._ctx_get()["prompt_pid"]
        counters = self.read_agent(bid)["counters"]
        update = {"prompt": copy.deepcopy(paragraphs)}
        if initial_message is not None:
            update["initial_message"] = subset.md_plate(initial_message)
        for attempt in (0, 1):
            body = {"op": {"type": "promptUpdated", "nodeId": pid, "update": update},
                    "expected_node_counters": {pid: counters.get(pid, 0)}}
            try:
                self.call("POST", f"/branches/{bid}/operations", body=body)
                break
            except HttpError as e:
                if e.status != 409 or attempt == 1 or not self.on("conflict_409"):
                    raise Conflict(str(e)) from None
                fresh = ((e.body.get("node_conflict") or {}).get("node_counters") or {})
                counters = dict(self.read_agent(bid)["counters"], **{k: v for k, v in fresh.items() if k == pid})
        self._dirty.add(bid)
        return self._read_back(bid, paragraphs, initial_message)

    def seal(self, slot, message):
        bid = self._slot(slot)
        if not isinstance(message, str) or not 1 <= len(message) <= 512:
            raise Refused("commit message must be 1..512 chars")
        h = self.read_agent(bid)["prompt_hash"]
        js = self.call("POST", f"/branches/{bid}/commits", body={"message": message})
        self._dirty.discard(bid)
        self._hash_at[js["head_commit"]] = h
        return js["head_commit"]

    def commits(self, slot):
        bid = self._slot(slot)
        head = self.call("GET", f"/branches/{bid}")["branch"]["head_commit"]
        return self.pages(f"/branches/{bid}/commits", {"head_commit_id": head}, shape="cursor", items="commits")

    def ensure_panel(self, slot, worlds, caps, grading):
        bid = self._slot(slot)
        self._ensure_northstars(bid)
        have = {s["name"]: s["persistent_id"] for s in
                (self.call("GET", f"/branches/{bid}/e2e-scenarios") or {}).get("scenarios") or []}
        panel = {}
        for w in worlds:
            contracts.validate("World", w)
            for cap in caps:
                key = f"{w['world_id']}@{cap}"
                if key not in have:
                    body = self._scenario_body(w, cap, grading, bid)
                    try:
                        js = self.call("POST", f"/branches/{bid}/e2e-scenarios", body=body)
                    except Refused as e:  # R20 gap: the "agent node" may be the prompt's parent
                        if getattr(e, "status", None) != 400 or "targetagentnode" not in str(e).lower():
                            raise  # #32: only an error about that field
                        g = self.call("GET", f"/branches/{bid}")
                        node = next((n for n in g.get("nodes") or []
                                     if n.get("persistent_id") == self._ctx_get()["prompt_pid"]), {})
                        if not node.get("parent_id"):
                            raise
                        self._ctx["agent_pid"] = body["targetAgentNodePersistentId"] = node["parent_id"]
                        js = self.call("POST", f"/branches/{bid}/e2e-scenarios", body=body)
                    have[key] = js["scenario"]["persistent_id"]
                    self._bodies[have[key]] = body
                self._caps[have[key]] = int(cap)
                panel[key] = have[key]
        return panel

    def _scenario_for_model(self, bid, pid, model):
        src = self._bodies.get(pid)
        if src is None:
            s = self.call("GET", f"/branches/{bid}/e2e-scenarios/{pid}")["scenario"]
            src = {"targetAgentNodePersistentId": s["target_agent_node_persistent_id"], "mode": s["mode"],
                   "seeds": s.get("seeds") or [], "targetEnvironment": s["target_environment"], "name": s["name"],
                   "adversarialPrompt": s.get("adversarial_prompt") or "",
                   "openingMessage": s.get("opening_message") or "",
                   "maxAdversaryMessages": s.get("max_adversary_messages"), "timeoutSeconds": s.get("timeout_seconds"),
                   "gradingScope": s.get("grading_scope") or {"mode": "all"},
                   "sourceRunId": s.get("source_run_id")}
            src = {k: v for k, v in src.items() if v is not None}  # a resumed loop: no null fields sent
            src.pop("maxAdversaryMessages", None)
            if self.on("max_messages") and s.get("max_adversary_messages"):
                src["maxAdversaryMessages"] = int(s["max_adversary_messages"])
            if self.on("business_hours"):
                src["respectBusinessHours"] = False
        name = f"{src['name']}#{model}"
        if (bid, name) in self._names:
            return self._names[(bid, name)]
        have = {s["name"]: s["persistent_id"] for s in
                (self.call("GET", f"/branches/{bid}/e2e-scenarios") or {}).get("scenarios") or []}
        if name in have:
            self._names[(bid, name)] = have[name]
            return have[name]
        body = dict(src, name=name, adversarialModel=model)
        npid = self.call("POST", f"/branches/{bid}/e2e-scenarios", body=body)["scenario"]["persistent_id"]
        self._bodies[npid], self._caps[npid] = body, self._caps.get(pid)
        self._names[(bid, name)] = npid
        return npid

    def start(self, slot, scenario_pid, inputs, adversary_model=None):
        bid = self._slot(slot)
        pid = self._scenario_for_model(bid, scenario_pid, adversary_model) if adversary_model else scenario_pid
        path = f"/branches/{bid}/e2e-scenarios/{pid}/run"

        def post():
            try:
                return self.call("POST", path, body=self._run_body(inputs))
            except Refused as e:
                if "northstar" not in str(e).lower() or not self.on("northstars"):
                    raise
                self._ensure_northstars(bid)
                return self.call("POST", path, body=self._run_body(inputs))
        return self._track(self._handle(bid, pid, self._start_run(pid, self._runs_path(bid, pid), post)))

    def _cap(self, slot, pid):
        if pid not in self._caps:
            s = self.call("GET", f"/branches/{slot}/e2e-scenarios/{pid}")["scenario"]
            self._caps[pid] = s.get("max_adversary_messages")
        return self._caps[pid]

    def extract_case(self, handle, message_id):
        slot, pid, rid = self._parse(handle)
        rec = self.fetch(handle)
        node = self._ctx_get()["prompt_pid"]
        ex = self.call("POST", f"/branches/{slot}/nodes/{node}/custom-evals/extract-from-run",
                       body={"run_id": rec["platform"]["target_run_id"], "message_id": message_id})
        body = {"name": f"{ex['suggested_name']}-{message_id[:8]}", "test_messages": ex["messages"],
                "variables": ex.get("variables") or {}, "source_run_id": ex["source_run_id"]}
        eid = self.call("POST", f"/branches/{slot}/nodes/{node}/custom-evals", body=body)["test"]["persistent_id"]
        self._cases[eid] = {"body": body, "on": {slot: eid}}
        return eid

    def _case_on(self, slot, case_pid, c):
        bid = self._slot(slot)
        if bid not in c["on"]:
            node = self._ctx_get()["prompt_pid"]
            c["on"][bid] = self.call("POST", f"/branches/{bid}/nodes/{node}/custom-evals",
                                     body=c["body"])["test"]["persistent_id"]
        return c["on"][bid]

    def _eval_run_path(self, slot, eid):
        return f"/branches/{self._slot(slot)}/custom-evals/{eid}/run"

    def _eval_runs_path(self, slot, eid):
        return f"/branches/{self._slot(slot)}/custom-evals/{eid}/runs"

    def _eval_run_body(self, slot, reps):
        return {"repetitions": int(reps)}

    # ------------------------------------------------------------ ship and roll back
    def _dt(self):
        c = self._ctx_get()
        return f"/workflows/{c['workflow_id']}/deployment-targets/{c['target_id']}"

    def _wait_checks(self):
        """Poll deployments/latest until it leaves checks_in_progress (up to checks_max_polls, #34)."""
        for _ in range(self.checks_max_polls):
            d = self.call("GET", self._dt() + "/deployments/latest")["deployment"]
            if d["status"] != "checks_in_progress" or not self.on("checks_in_progress"):
                return d
            self.sleep(self.poll_interval)
        raise Transient("deployment checks did not finish")

    def _main_deployment(self):
        rows = (self.call("GET", self._dt() + "/deployments") or {}).get("deployments") or []
        live = [d for d in rows if (d.get("traffic_split") or 0) > 0]
        main = max(live, key=lambda d: d["traffic_split"]) if live else None
        return main, live, rows

    def promote(self, slot):
        bid = self._slot(slot)
        if bid in self._dirty:
            raise Refused("slot has unsealed changes: seal before promote (deploys exclude working changes)")
        self._no_live_runs("promote")
        if self.on("checks_in_progress"):
            self._wait_checks()
        acc = self.call("GET", self._dt() + "/deploy-access")
        if not acc.get("can_deploy", True):
            raise Refused(f"deploy refused: {acc.get('reason')}")
        prev, _, _ = self._main_deployment()
        try:
            js = self.call("POST", self._dt() + "/deployments", body={"branch_id": bid})
        except Transient:  # D8: the reply was lost; adopt a new deployment of this HEAD, else re-raise
            head = (self.call("GET", f"/branches/{bid}").get("branch") or {}).get("head_commit")
            d = self.call("GET", self._dt() + "/deployments/latest")["deployment"]
            if not head or d.get("commit_id") != head or (prev and d["id"] == prev["id"]):
                raise
            js = d
        status = js.get("status")
        if status == "checks_in_progress" and self.on("checks_in_progress"):
            d = self._wait_checks()
            status = d["status"] if d["id"] == js["id"] else status
        if status in ("checks_failed", "failed"):
            raise Refused(f"deployment {js['id']} {status}")
        return {"kind": "deploy", "id": js["id"], "previous_id": prev["id"] if prev else None}

    def rollback(self, promotion):
        if promotion.get("kind") == "human_step":
            return {"kind": "human_step", "id": promotion.get("previous_id"), "previous_id": promotion.get("id")}
        prev = promotion.get("previous_id")
        if not prev:
            raise Refused("promotion has no previous deployment")
        if self.on("checks_in_progress"):
            self._wait_checks()
        body = {"entries": [{"deployment_id": prev, "traffic_split": 100}], "main_deployment_id": prev}
        try:
            js = self.call("PUT", self._dt() + "/traffic-split", body=body)
            if js.get("requires_confirmation") and self.on("requires_confirmation"):
                js = self.call("PUT", self._dt() + "/traffic-split", body=dict(body, acknowledge_warnings=True))
        except Transient:  # D8: a lost reply is read back; the split is idempotent, so one re-send is safe
            js = {}
            if self.production()["main_id"] != prev:
                ack = dict(body, acknowledge_warnings=True) if self.on("requires_confirmation") else body
                js = self.call("PUT", self._dt() + "/traffic-split", body=ack)
        prod = self.production()
        if js.get("requires_confirmation") or prod["main_id"] != prev:
            raise Refused(f"rollback to {prev} not applied (main is {prod['main_id']}): "
                          f"{'; '.join(js.get('warnings') or []) or 'no warnings'}")
        return prod

    def production(self):
        main, live, _ = self._main_deployment()
        if not main:
            raise Refused("no live deployment")
        return {"main_id": main["id"], "traffic": [{"id": d["id"], "pct": d["traffic_split"]} for d in live],
                "experiment_active": self._experiment_active(), "prompt_hash": self._commit_hash(main)}

    def _commit_hash(self, d):
        cid = d.get("commit_id")
        if cid in self._hash_at:
            return self._hash_at[cid]
        c = self._ctx_get()
        for b in self.call("GET", f"/workflows/{c['workflow_id']}/branches") or []:
            if b.get("name") == d.get("branch_name") and b.get("head_commit") == cid and b["id"] not in self._dirty:
                self._hash_at[cid] = self.read_agent(b["id"])["prompt_hash"]
                return self._hash_at[cid]
        return f"commit:{cid}"


# ====================================================================== versions
class VersionsAdapter(_Base):
    mode = "versions"

    def _ctx_get(self):
        if self._ctx:
            return self._ctx
        wf = self._workflow()
        live = self._live(wf["id"])
        nodes = self._nodes(live["id"])
        prompt = next(n for n in nodes if n.get("type") == "prompt")
        self._ctx = {"workflow_id": wf["id"], "main": live["id"], "prompt_pid": prompt["persistent_id"],
                     "agent_pid": prompt["persistent_id"],
                     "engine": "v2" if live.get("workflow_version") == 2 else "v3",
                     "tools": sorted(n.get("name", "") for n in nodes if n.get("type") == "tool"),
                     "outputs": self._recent_outputs(wf["id"])}
        return self._ctx

    def _live(self, wid):
        rows = self.pages(f"/workflows/{wid}/versions")
        live = next((v for v in rows if v.get("is_live") and v.get("environment") == self.environment), None)
        if not live:
            raise Refused(f"no live version in {self.environment}")
        return live

    def _nodes(self, vid):
        return (self.call("GET", f"/versions/{vid}/nodes") or {}).get("data") or []

    def _prompt_node(self, vid):
        pid = self._ctx_get()["prompt_pid"]
        return next(n for n in self._nodes(vid) if n.get("persistent_id") == pid)

    def _main_slot(self):
        return self._ctx_get()["main"]

    def _slot(self, slot):
        c = self._ctx_get()
        return c["main"] if slot == "main" else self._names.get(slot, slot)

    def _ns_path(self, slot):
        return f"/nodes/{self._prompt_node(self._slot(slot))['id']}/northstars"

    def _generate_body(self, slot):
        return {"version_id": self._slot(slot)}

    def _ns_extra(self, slot):
        return {"version_id": self._slot(slot)}

    def _runs_path(self, slot, pid):
        return f"/e2e-scenarios/{pid}/runs"

    def read_agent(self, slot):
        vid = self._slot(slot)
        return self._snapshot(vid, self._prompt_node(vid), {})

    def make_slot(self, name, base):
        if name in self._names:
            return self._names[name]
        js = self.call("POST", f"/versions/{self._slot(base)}/fork")
        self._names[name] = js["id"]
        self._ensure_northstars(js["id"])
        return js["id"]

    def write_prompt(self, slot, paragraphs, initial_message=None):
        vid = self._slot(slot)
        self._check_plate(vid, paragraphs, initial_message)
        node = self._prompt_node(vid)
        body = {"type": "prompt", "prompt_md": subset.plate_md(paragraphs)}
        if initial_message is not None:
            body["initial_message"] = subset.md_plate(initial_message)
        try:
            self.call("PUT", f"/versions/{vid}/nodes/{node['id']}", body=body)
        except HttpError as e:
            raise Conflict(f"{e} (a locked or live version cannot be edited: fork it)") from None
        self._dirty.add(vid)
        return self._read_back(vid, paragraphs, initial_message)

    def seal(self, slot, message):
        vid = self._slot(slot)
        if not isinstance(message, str) or not 1 <= len(message) <= 512:
            raise Refused("commit message must be 1..512 chars")
        self._hash_at[vid] = self.read_agent(vid)["prompt_hash"]
        self._dirty.discard(vid)
        return vid  # a version is the unit; there is no commit call

    def ensure_panel(self, slot, worlds, caps, grading):
        vid = self._slot(slot)
        self._ensure_northstars(vid)
        panel = {}
        for w in worlds:
            contracts.validate("World", w)
            for cap in caps:
                key = f"{w['world_id']}@{cap}"
                mk = (vid, key)
                if mk not in self._names:
                    body = self._scenario_body(w, cap, grading, vid)
                    body.update(targetUseCaseId=self._ctx_get()["workflow_id"], validationVersionId=vid)
                    js = self.call("POST", "/e2e-scenarios/", body=body)
                    self._names[mk] = js["scenario"]["persistent_id"]
                    self._bodies[self._names[mk]] = body
                self._caps[self._names[mk]] = int(cap)
                panel[key] = self._names[mk]
        return panel

    def start(self, slot, scenario_pid, inputs, adversary_model=None):
        vid = self._slot(slot)
        pid = scenario_pid
        if adversary_model:
            src = self._bodies.get(scenario_pid)
            if src is None:
                raise Refused("versions mode: a model variant needs a scenario made by this adapter")
            mk = (vid, f"{src['name']}#{adversary_model}")
            if mk not in self._names:
                body = dict(src, name=mk[1], adversarialModel=adversary_model)
                self._names[mk] = self.call("POST", "/e2e-scenarios/", body=body)["scenario"]["persistent_id"]
                self._caps[self._names[mk]] = self._caps.get(scenario_pid)
            pid = self._names[mk]
        body = dict(self._run_body(inputs), versionId=vid)

        def post():
            try:
                return self.call("POST", f"/e2e-scenarios/{pid}/run", body=body)
            except Refused as e:
                if "northstar" not in str(e).lower() or not self.on("northstars"):
                    raise
                self._ensure_northstars(vid)
                return self.call("POST", f"/e2e-scenarios/{pid}/run", body=body)
        return self._track(self._handle(vid, pid, self._start_run(pid, self._runs_path(vid, pid), post)))

    def _fallback_turns(self, target):
        msgs = (self.call("GET", f"/adversarial-tests/runs/{target}/messages") or {}).get("messages") or []
        out = []
        for m in msgs:
            mm = m.get("message") or {}
            role = {"assistant": "agent", "user": "buyer"}.get(mm.get("role"))
            if role:
                out.append({"i": len(out), "role": role, "text": mm.get("content") or "", "tool_calls": [],
                            "message_id": None})
        return out

    def extract_case(self, handle, message_id):
        vid, pid, rid = self._parse(handle)
        rec = self.fetch(handle)
        node = self._prompt_node(vid)["id"]
        ex = self.call("POST", f"/nodes/{node}/custom-evals/extract-from-run",
                       body={"run_id": rec["platform"]["target_run_id"], "message_id": message_id})
        body = {"name": f"{ex['suggested_name']}-{message_id[:8]}", "test_messages": ex["messages"],
                "variables": ex.get("variables") or {}, "source_run_id": ex["source_run_id"]}
        test = self.call("POST", f"/nodes/{node}/custom-evals", body=body)["test"]
        eid = test.get("persistent_id") or test["id"]
        self._cases[eid] = {"body": body, "on": {}}
        return eid

    def _case_on(self, slot, case_pid, c):
        return case_pid  # node-scoped; run against any version with version_id

    def _eval_run_path(self, slot, eid):
        return f"/custom-evals/{eid}/run"

    def _eval_runs_path(self, slot, eid):
        return f"/custom-evals/{eid}/runs"

    def _eval_run_body(self, slot, reps):
        return {"version_id": self._slot(slot), "repetitions": int(reps)}

    def promote(self, slot):
        vid = self._slot(slot)
        if vid in self._dirty:
            raise Refused("slot has unsealed changes: seal before promote")
        prev = self._live(self._ctx_get()["workflow_id"])
        if self.on("engine_v2") and self._engine_of(vid) == "v2":
            return {"kind": "human_step", "id": vid, "previous_id": prev["id"]}
        self._no_live_runs("promote")
        body = {"environment": self.environment}
        if prev["id"] != vid:
            body["unpublish_version_id"] = prev["id"]
        self._publish(vid, body)
        return {"kind": "publish", "id": vid, "previous_id": prev["id"]}

    def _publish(self, vid, body):
        """POST publish; a lost reply (Transient) is read back: success only if vid is now live (D8)."""
        try:
            self.call("POST", f"/versions/{vid}/publish", body=body)
        except Transient:
            if self._live(self._ctx_get()["workflow_id"])["id"] != vid:
                raise

    def _engine_of(self, vid):
        v = self.call("GET", f"/versions/{vid}/")
        return "v2" if v.get("workflow_version") == 2 else "v3"

    def rollback(self, promotion):
        if promotion.get("kind") == "human_step":
            return {"kind": "human_step", "id": promotion.get("previous_id"), "previous_id": promotion.get("id")}
        prev = promotion["previous_id"]
        cur = self._live(self._ctx_get()["workflow_id"])
        if cur["id"] != prev:
            self._publish(prev, {"environment": self.environment, "unpublish_version_id": cur["id"]})
        prod = self.production()
        if prod["main_id"] != prev:
            raise Refused(f"rollback to {prev} not applied (live is {prod['main_id']})")
        return prod

    def production(self):
        live = self._live(self._ctx_get()["workflow_id"])
        h = self._hash_at.get(live["id"]) or self.read_agent(live["id"])["prompt_hash"]
        return {"main_id": live["id"], "traffic": [{"id": live["id"], "pct": 100}],
                "experiment_active": self._experiment_active(), "prompt_hash": h}


# ====================================================================== detection
def detect(transport, workflow_id=None, **kw):
    """R20 order: (1) the workflow lists deployment targets; (2) a branch has a committed HEAD; else versions."""
    probe = _Base(transport, workflow_id, **{k: v for k, v in kw.items() if k in ("sleep", "max_retries")})
    wf = probe._workflow()
    if wf.get("deployment_targets"):
        return BranchesAdapter(transport, wf["id"], **kw)
    try:  # #25: an unreadable branches listing means versions; an auth refusal aborts
        branches = probe.call("GET", f"/workflows/{wf['id']}/branches") or []
    except (Refused, Conflict) as e:
        if getattr(e, "status", None) in AUTH:
            raise
        branches = []
    if not isinstance(branches, list):
        branches = (branches or {}).get("data") or []
    if any(b.get("head_commit") for b in branches):
        return BranchesAdapter(transport, wf["id"], **kw)
    return VersionsAdapter(transport, wf["id"], **kw)
