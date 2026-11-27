"""PlatformSim and compile_scenario (L3): HappyRobot's own E2E adversary through an HRAdapter.

    compile_scenario(world, cap, grading, *, agent_pid=NIL_UUID, adversary_model=None) -> POST body for
        /branches/{id}/e2e-scenarios; name "<world_id>@<cap>", maxAdversaryMessages = cap (never the 8-message
        default), respectBusinessHours False, the persona in the twin protocol. The adapter passes agent_pid.
    PlatformSim(adapter, grading=None, concurrency=4, poll_s=5.0, sleep=time.sleep, ...)
        .run(reqs, on_done)   ensure_panel per slot, start up to `concurrency`, list-and-match poll, fetch
        .replay(rec, pivot_i, arm, n)   one custom eval at the pivot's message id, n repetitions (one turn)
        .capacity()

RateLimited sleeps retry_after and retries without counting; Transient retries up to max_retries, then the
request reports one env_error record (never a loss).
"""
import copy
import datetime as _dt
import time

from .. import contracts
from ..contracts import RateLimited, Transient
from . import protocol as P

NIL_UUID = "00000000-0000-0000-0000-000000000000"
TIMEOUT_S = 600


def compile_scenario(world, cap, grading, *, agent_pid=NIL_UUID, adversary_model=None):
    contracts.validate("World", world)
    if not (isinstance(cap, int) and 1 <= cap <= 100):
        raise ValueError(f"cap {cap!r}: maxAdversaryMessages takes 1..100")
    body = {"name": f"{world['world_id']}@{cap}", "mode": "agent_isolated", "seeds": [],
            "targetEnvironment": "development", "targetAgentNodePersistentId": agent_pid,
            "adversarialPrompt": P.hr_prompt(world), "maxAdversaryMessages": cap, "timeoutSeconds": TIMEOUT_S,
            "respectBusinessHours": False, "gradingScope": copy.deepcopy(grading)}
    if world.get("opening"):
        body["openingMessage"] = world["opening"]
    if adversary_model:
        body["adversarialModel"] = adversary_model
    return body


def _now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


class PlatformSim:
    name = "platform"

    def __init__(self, adapter, *, grading=None, concurrency=4, poll_s=5.0, sleep=time.sleep, max_retries=3,
                 max_polls=720, pairs_per_min=None, inputs_fn=None):
        self.adapter, self.grading = adapter, grading or {"mode": "all"}
        self.concurrency, self.poll_s, self.sleep = concurrency, poll_s, sleep
        self.max_retries, self.max_polls = max_retries, max_polls
        self.pairs_per_min = pairs_per_min
        self.inputs_fn = inputs_fn or P.variables_for
        self._cases, self._handles = {}, {}  # (handle, message_id) -> case pid; req_id -> start handle

    def _retry(self, fn, tries=None):
        tries = self.max_retries if tries is None else tries
        n = 0
        while True:
            try:
                return fn()
            except RateLimited as e:
                self.sleep(e.retry_after)
            except Transient:
                n += 1
                if n > tries:
                    raise
                self.sleep(self.poll_s)

    def _error_record(self, req, t0, ended_by="error"):
        return contracts.validate("RunRecord", {"req_id": req["req_id"], "status": "env_error", "turns": [],
                                                "ended_by": ended_by, "t0": t0, "t1": _now()})

    def run(self, reqs, on_done):
        for r in reqs:
            contracts.validate("RunRequest", r)
        panels, dead = {}, set()
        for slot, cap in dict.fromkeys((r["arm"]["slot"], r["cap"]) for r in reqs):
            group = [r for r in reqs if (r["arm"]["slot"], r["cap"]) == (slot, cap)]
            ws = list({r["world"]["world_id"]: r["world"] for r in group}.values())
            try:
                got = self._retry(lambda: self.adapter.ensure_panel(slot, ws, [cap], self.grading))
            except Transient:  # the panel never came up: each of its requests is one env_error, never a loss
                dead.add((slot, cap))
                for r in group:
                    on_done(self._error_record(r, _now()))
                continue
            panels.setdefault(slot, {}).update(got)
        queue = [r for r in reqs if (r["arm"]["slot"], r["cap"]) not in dead]
        inflight = {}  # handle -> (req, t0, polls)
        while queue or inflight:
            while queue and len(inflight) < self.concurrency:
                req = queue.pop(0)
                t0 = _now()
                pid = panels[req["arm"]["slot"]][f"{req['world']['world_id']}@{req['cap']}"]
                try:
                    h = self._retry(lambda: self.adapter.start(req["arm"]["slot"], pid, self.inputs_fn(req["world"]),
                                                               req["adversary_model"]))
                except Transient:
                    on_done(self._error_record(req, t0))
                    continue
                inflight[h] = [req, t0, 0]
            if not inflight:
                continue
            done_any = False
            for slot in dict.fromkeys(v[0]["arm"]["slot"] for v in inflight.values()):
                hs = [h for h, v in inflight.items() if v[0]["arm"]["slot"] == slot]
                try:
                    rows = self._retry(lambda: self.adapter.poll(slot, hs))
                except Transient:
                    rows = []
                terminal = {row.get("handle") for row in rows if row.get("terminal")}
                for h in hs:  # every round counts toward max_polls, answered or not, so a dead poll ends
                    inflight[h][2] += 1
                    req, t0, polls = inflight[h]
                    if h in terminal:
                        done_any = True
                        del inflight[h]
                        on_done(self._fetch(h, req, t0))
                    elif polls >= self.max_polls:
                        done_any = True
                        del inflight[h]
                        on_done(self._error_record(req, t0, "timeout"))
            if inflight and not done_any:
                self.sleep(self.poll_s)

    def _fetch(self, handle, req, t0):
        try:
            rec = self._retry(lambda: self.adapter.fetch(handle))
        except Transient:
            return self._error_record(req, t0)
        rec = copy.deepcopy(rec)
        rec["req_id"] = req["req_id"]
        self._handles[req["req_id"]] = handle
        return contracts.validate("RunRecord", rec)

    def replay(self, rec, pivot_i, arm, n):
        contracts.validate("Arm", arm)
        if not (isinstance(pivot_i, int) and 0 <= pivot_i < len(rec["turns"])):
            raise ValueError(f"replay: pivot_i {pivot_i} outside 0..{len(rec['turns']) - 1}")
        mid = rec["turns"][pivot_i].get("message_id")
        handle = self._handles.get(rec["req_id"]) or (rec.get("platform") or {}).get("handle")
        if not mid or not handle:
            raise ValueError("replay on the platform needs the run handle and the pivot's message_id")
        key = (handle, mid)
        if key not in self._cases:
            self._cases[key] = self._retry(lambda: self.adapter.extract_case(handle, mid))
        case = self._cases[key]
        t0 = _now()
        results = self._retry(lambda: self.adapter.run_case(arm["slot"], case, n))
        out = []
        prefix = copy.deepcopy(rec["turns"][:pivot_i])
        for j, res in enumerate(results):
            text = "\n".join(m.get("text") or m.get("content") or "" for m in res.get("output_messages") or []
                             if m.get("role") in ("agent", "assistant", None))
            turns = prefix + [{"i": pivot_i, "role": "agent", "text": text, "tool_calls": [],
                               "message_id": None}]
            r = {"req_id": f"{rec['req_id']}~{arm['prompt_hash'][:8]}~{pivot_i}~{j}", "status": "ok",
                 "turns": turns, "ended_by": "agent_end",
                 "platform": {"handle": case, "target_run_id": None,
                              "result_state": "passed" if res.get("passed") else "failed", "audit_remarks": [],
                              "outputs": {"passed": bool(res.get("passed")),
                                          "judge_reasoning": res.get("judge_reasoning") or ""}},
                 "t0": t0, "t1": _now()}
            out.append(contracts.validate("RunRecord", r))
        return out

    def capacity(self):
        ppm = self.pairs_per_min if self.pairs_per_min is not None else round(self.concurrency * 60.0 / 90.0 / 2, 2)
        return {"concurrency": self.concurrency, "pairs_per_min": ppm}
