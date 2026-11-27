"""Deterministic stand-ins for the three outside worlds (L0), so every lane tests without the network.

StubSimulator  the Simulator interface: a Bernoulli sale per (world, prompt_hash), seeded, with a
               shared random stream across arms (rho) so pairs are correlated like real ones.
StubAdapter    an in-memory HRAdapter: slots, seal, panel, start/poll/fetch, custom-eval cases,
               promote/rollback/production, fault injection and a log of mutating calls.
StubLLM        recorded replies keyed by llm.request_key(...); also a queue or a responder function.
"""
import copy
import datetime as _dt
import hashlib
import json
import re

from . import contracts, llm
from .contracts import Conflict, Mismatch, RateLimited, Refused, Transient  # noqa: F401 (re-exported)

_EPOCH = _dt.datetime(2026, 11, 28, 9, 0, 0, tzinfo=_dt.timezone.utc)
_VAR_RE = re.compile(r"\{\{\s*([A-Za-z0-9_\-]+)\.([A-Za-z0-9_\-]+)\s*\}\}")


def _iso(seconds):
    return (_EPOCH + _dt.timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def md_to_paragraphs(md):
    """One Paragraph per line; {{group.var}} becomes a variable chip (fake_hr's Plate shape)."""
    paras = []
    for line in (md or "").split("\n"):
        children, pos = [], 0
        for m in _VAR_RE.finditer(line):
            if m.start() > pos:
                children.append({"text": line[pos:m.start()]})
            children.append({"type": "variable", "children": [{"text": ""}],
                             "group_id": m.group(1), "variable_id": m.group(2)})
            pos = m.end()
        if pos < len(line) or not children:
            children.append({"text": line[pos:]})
        paras.append({"type": "paragraph", "children": children})
    return paras


def paragraphs_to_md(paragraphs):
    out = []
    for p in paragraphs:
        out.append("".join("{{%s.%s}}" % (c["group_id"], c["variable_id"]) if c.get("type") == "variable"
                           else c.get("text", "") for c in p.get("children", [])))
    return "\n".join(out)


WEAK_PROMPT_MD = ("You are a sales agent for FreightCo calling {{inputs.company_name}}.\n"
                  "Tell the customer about our freight services and get them to buy.\n"
                  "Be brief.")


# ================================================================== StubSimulator
class StubSimulator:
    """p: None (base everywhere) | float | dict | callable(world, arm) -> float.
    A dict is looked up by (world_id, prompt_hash), then prompt_hash, then (world_id, None), then base.
    rho: probability that an arm's draw comes from the stream shared by every arm on the same
    (world, replicate); otherwise it uses its own stream. Marginal P(sale) stays p."""

    def __init__(self, p=None, *, seed=0, rho=0.5, base=0.4, name="twin", error_rate=0.0,
                 concurrency=4, pairs_per_min=60.0):
        self.p, self.seed, self.rho, self.base, self.name = p, seed, rho, base, name
        self.error_rate, self._capacity = error_rate, {"concurrency": concurrency, "pairs_per_min": pairs_per_min}
        self.requests, self.records, self.log = {}, {}, []
        self._clock = 0

    # -- probability and draws
    def prob(self, world, arm):
        p = self.p
        if p is None:
            return self.base
        if callable(p):
            return float(p(world, arm))
        if isinstance(p, dict):
            for k in ((world["world_id"], arm["prompt_hash"]), arm["prompt_hash"], (world["world_id"], None)):
                if k in p:
                    return float(p[k])
            return self.base
        return float(p)

    def _u(self, *parts):
        h = hashlib.sha256(json.dumps([self.seed, *parts], default=str).encode()).digest()
        return int.from_bytes(h[:8], "big") / 2 ** 64

    def sold(self, world, arm, replicate, salt=""):
        wid, ph = world["world_id"], arm["prompt_hash"]
        shared = self._mix_shared(wid, replicate, ph, salt)
        u = self._u("shared", wid, replicate, salt) if shared else self._u("own", wid, replicate, ph, salt)
        return u < self.prob(world, arm)

    def _mix_shared(self, wid, replicate, ph, salt):
        return self._u("mix", wid, replicate, ph, salt) < self.rho

    # -- records
    def _script(self, req, sold, rid):
        world, arm = req["world"], req["arm"]
        price = float(world["hidden"]["reservation"])
        offer = f"[stub {arm['prompt_hash'][:8]}] Our offer is {price:g}."
        turns = [("agent", "Hi, this is the stub seller.", []), ("buyer", world["opening"], []),
                 ("agent", offer, [])]
        if sold:
            turns += [("buyer", f"ACCEPT {price:g}", []),
                      ("agent", "Great, booking it now.",
                       [{"name": "log_outcome", "arguments": {"outcome": "success", "amount": price}}])]
        else:
            turns += [("buyer", "WALK", []),
                      ("agent", "Understood, thank you.", [{"name": "log_outcome", "arguments": {"outcome": "failure"}}])]
        return [{"i": i, "role": r, "text": t, "tool_calls": tc, "message_id": f"{rid}-m{i}"}
                for i, (r, t, tc) in enumerate(turns)], price

    def _record(self, req, rid, sold, turns, price, ended_by=None):
        t0 = self._clock
        self._clock += 90
        rec = {"req_id": rid, "status": "ok", "turns": turns,
               "ended_by": ended_by or ("buyer_accept" if sold else "buyer_walk"),
               "t0": _iso(t0), "t1": _iso(t0 + 90)}
        if req["engine"] == "platform":
            rec["platform"] = {"handle": f"stub-{rid}", "target_run_id": f"run-{rid}",
                               "result_state": "completed", "audit_remarks": [],
                               "outputs": {"outcome": "success" if sold else "failure",
                                           "amount": price if sold else None}, "credits": 1.0}
        return contracts.validate("RunRecord", rec)

    def make_record(self, req):
        contracts.validate("RunRequest", req)
        rid = req["req_id"]
        if self.error_rate and self._u("err", rid) < self.error_rate:
            t0 = self._clock
            self._clock += 5
            return contracts.validate("RunRecord", {"req_id": rid, "status": "env_error", "turns": [],
                                                    "ended_by": "error", "t0": _iso(t0), "t1": _iso(t0 + 5)})
        if req["cap"] < 2:  # the cap counts buyer messages; the script needs two
            turns, price = self._script(req, False, rid)
            return self._record(req, rid, False, turns[:2], price, ended_by="cap")
        sold = self.sold(req["world"], req["arm"], req["replicate"])
        turns, price = self._script(req, sold, rid)
        return self._record(req, rid, sold, turns, price)

    # -- Simulator interface
    def run(self, reqs, on_done):
        for req in reqs:
            rec = self.make_record(req)
            self.requests[req["req_id"]], self.records[req["req_id"]] = copy.deepcopy(req), rec
            self.log.append(req["req_id"])
            on_done(copy.deepcopy(rec))

    def replay(self, rec, pivot_i, arm, n):
        """n continuations of rec from turn pivot_i under arm; turns [0, pivot_i) are kept byte for byte."""
        contracts.validate("Arm", arm)
        req = self.requests.get(rec["req_id"])
        if req is None:
            raise KeyError(f"replay: {rec['req_id']} was not run on this simulator")
        if not 0 <= pivot_i <= len(rec["turns"]):
            raise ValueError(f"replay: pivot_i {pivot_i} outside 0..{len(rec['turns'])}")
        prefix = copy.deepcopy(rec["turns"][:pivot_i])
        out = []
        for j in range(n):
            rid = f"{rec['req_id']}~{arm['prompt_hash'][:8]}~{pivot_i}~{j}"
            r2 = dict(req, req_id=rid, arm=arm)
            sold = self.sold(req["world"], arm, req["replicate"], salt=f"replay:{pivot_i}:{j}")
            script, price = self._script(r2, sold, rid)
            start = min(pivot_i, len(script) - 2)
            cont = [dict(t, i=pivot_i + k) for k, t in enumerate(script[start:])]
            out.append(self._record(r2, rid, sold, prefix + cont, price))
        return out

    def capacity(self):
        return dict(self._capacity)


# ================================================================== StubAdapter
class StubAdapter:
    """An in-memory HRAdapter (CONTRACT.md "HappyRobot adapter"). Slot ids are returned by make_slot;
    "main" is protected (fake_hr CHOICE 1). fail_next() injects adapter errors for loop tests."""
    PROMPT_PID, AGENT_PID = "node-prompt", "node-agent"

    def __init__(self, paragraphs=None, *, mode="branches", engine="v3", sim=None, seed=0, hash_fn=None,
                 polls_to_finish=1, northstars=None, initial_message="Hi, this is Alex from FreightCo."):
        if mode not in ("branches", "versions"):
            raise ValueError("mode is branches or versions")
        self.mode, self.engine, self.polls_to_finish = mode, engine, polls_to_finish
        self.sim = sim or StubSimulator(seed=seed, name="platform")
        self.hash_fn = hash_fn or contracts.canonical_hash
        self.northstars = list(northstars or ["ns-close", "ns-floor"])
        self._n = 0
        paras = copy.deepcopy(paragraphs) if paragraphs is not None else md_to_paragraphs(WEAK_PROMPT_MD)
        contracts.validate("Snapshot", {"slot": "main", "paragraphs": paras, "prompt_md": "",
                                        "initial_message": initial_message, "model": "stub", "counters": {},
                                        "prompt_hash": ""})
        state = {"paragraphs": paras, "initial_message": initial_message}
        self.slots = {"main": {"work": copy.deepcopy(state), "sealed": copy.deepcopy(state),
                               "counters": {self.PROMPT_PID: 1}, "commits": [], "protected": True}}
        self.names = {"main": "main"}
        self.panels, self.scenarios, self.runs, self.cases = {}, {}, {}, {}
        self.deployments = {"dp-0": {"paragraphs": copy.deepcopy(paras), "prompt_hash": self.hash_fn(paras)}}
        self._prod = {"main_id": "dp-0", "traffic": [{"id": "dp-0", "pct": 100}], "experiment_active": False}
        self.calls, self._faults, self._starts = [], [], {}

    # -- helpers
    def _id(self, prefix):
        self._n += 1
        return f"{prefix}-{self._n}"

    def fail_next(self, exc, times=1, ops=None):
        """The next `times` calls to any of `ops` (all methods when None) raise exc (instance or class)."""
        self._faults.append([exc, times, set(ops) if ops else None])

    def _enter(self, op, mutating=False, **args):
        for f in self._faults:
            exc, left, ops = f
            if left > 0 and (ops is None or op in ops):
                f[1] -= 1
                raise exc() if isinstance(exc, type) else exc
        if mutating:
            self.calls.append({"op": op, **args})

    def _slot(self, slot):
        if slot not in self.slots:
            raise Refused(f"unknown slot {slot!r}")
        return self.slots[slot]

    # -- HRAdapter interface
    def describe(self):
        self._enter("describe")
        return {"mode": self.mode, "engine": self.engine, "cluster": "stub", "workflow_id": "wf-stub",
                "prompt_pid": self.PROMPT_PID, "agent_pid": self.AGENT_PID, "northstars": list(self.northstars),
                "tools": ["log_outcome"], "outputs": ["outcome", "amount"],
                "spec_hash": contracts.canonical_hash("stub-adapter-v1")}

    def read_agent(self, slot):
        self._enter("read_agent")
        s = self._slot(slot)
        paras = copy.deepcopy(s["work"]["paragraphs"])
        return contracts.validate("Snapshot", {
            "slot": slot, "paragraphs": paras, "prompt_md": paragraphs_to_md(paras),
            "initial_message": s["work"]["initial_message"], "model": "stub-seller",
            "counters": dict(s["counters"]), "prompt_hash": self.hash_fn(paras)})

    def make_slot(self, name, base):
        self._enter("make_slot")
        if name in self.names:
            return self.names[name]
        b = self._slot(base)
        sid = self._id("br")
        self.slots[sid] = {"work": copy.deepcopy(b["sealed"]), "sealed": copy.deepcopy(b["sealed"]),
                           "counters": {self.PROMPT_PID: 1}, "commits": [], "protected": False}
        self.names[name] = sid
        self.calls.append({"op": "make_slot", "name": name, "base": base, "slot": sid})
        return sid

    def write_prompt(self, slot, paragraphs, initial_message=None):
        self._enter("write_prompt", mutating=True, slot=slot, prompt_hash=self.hash_fn(paragraphs))
        s = self._slot(slot)
        if s["protected"]:
            raise Refused("main is protected: fork a slot first")
        errs = contracts.errors("Snapshot", {"slot": slot, "paragraphs": paragraphs, "prompt_md": "",
                                             "initial_message": None, "model": "stub", "counters": {},
                                             "prompt_hash": ""})
        if errs:
            raise Refused(f"invalid Plate: {errs[:3]}")
        s["work"]["paragraphs"] = copy.deepcopy(paragraphs)
        if initial_message is not None:
            s["work"]["initial_message"] = initial_message
        s["counters"][self.PROMPT_PID] += 1
        return self.read_agent(slot)

    def seal(self, slot, message):
        self._enter("seal", mutating=True, slot=slot)
        s = self._slot(slot)
        if not isinstance(message, str) or len(message) > 512:
            raise Refused("commit message must be a string of <= 512 chars")
        cid = self._id("cm" if self.mode == "branches" else "ver")
        s["sealed"] = copy.deepcopy(s["work"])
        s["commits"].append({"id": cid, "message": message, "prompt_hash": self.hash_fn(s["work"]["paragraphs"])})
        return cid

    def ensure_panel(self, slot, worlds, caps, grading):
        self._enter("ensure_panel")
        self._slot(slot)
        panel = self.panels.setdefault(slot, {})
        for w in worlds:
            contracts.validate("World", w)
            for cap in caps:
                key = f"{w['world_id']}@{cap}"
                if key not in panel:
                    pid = self._id("sc")
                    panel[key] = pid
                    self.scenarios[pid] = {"slot": slot, "world": copy.deepcopy(w), "cap": cap, "grading": grading}
                    self.calls.append({"op": "ensure_panel", "slot": slot, "key": key, "pid": pid})
        return dict(panel)

    def start(self, slot, scenario_pid, inputs, adversary_model=None):
        self._enter("start", mutating=True, slot=slot, scenario=scenario_pid)
        s = self._slot(slot)
        sc = self.scenarios.get(scenario_pid)
        if sc is None or sc["slot"] != slot:
            raise Refused(f"scenario {scenario_pid!r} is not on slot {slot!r}")
        handle = self._id("h")
        rep = self._starts.get((slot, scenario_pid), 0)
        self._starts[(slot, scenario_pid)] = rep + 1
        req = {"req_id": handle, "pair_id": handle,
               "arm": {"arm": "candidate", "slot": slot, "prompt_hash": self.hash_fn(s["work"]["paragraphs"])},
               "world": sc["world"], "cap": sc["cap"], "adversary_model": adversary_model or "platform-default",
               "replicate": rep, "engine": "platform"}
        box = []
        self.sim.run([req], box.append)
        self.runs[handle] = {"slot": slot, "pid": scenario_pid, "polls": 0, "record": box[0],
                             "inputs": copy.deepcopy(inputs), "respectBusinessHours": False}
        return handle

    def poll(self, slot, handles):
        self._enter("poll")
        out = []
        for h in handles:
            r = self.runs.get(h)
            if r is None or r["slot"] != slot:
                out.append({"handle": h, "terminal": True, "result_state": "failed", "target_run_id": None,
                            "error": "not found"})
                continue
            r["polls"] += 1
            done = r["polls"] >= self.polls_to_finish
            rec = r["record"]
            env_err = rec["status"] == "env_error"
            out.append({"handle": h, "terminal": done,
                        "result_state": ("failed" if env_err else rec["platform"]["result_state"]) if done
                        else "generating",
                        "target_run_id": rec.get("platform", {}).get("target_run_id") if done else None,
                        "error": "env_error" if done and env_err else None})
        return out

    def fetch(self, handle):
        self._enter("fetch")
        r = self.runs.get(handle)
        if r is None:
            raise Refused(f"unknown handle {handle!r}")
        if r["polls"] < self.polls_to_finish:
            raise Transient(f"run {handle} is not terminal yet")
        return copy.deepcopy(r["record"])

    def extract_case(self, handle, message_id):
        self._enter("extract_case", mutating=True, handle=handle, message_id=message_id)
        r = self.runs.get(handle)
        if r is None:
            raise Refused(f"unknown handle {handle!r}")
        idx = [t["i"] for t in r["record"]["turns"] if t.get("message_id") == message_id]
        if not idx:
            raise Refused(f"message {message_id!r} not in run {handle!r}")
        pid = self._id("ce")
        self.cases[pid] = {"handle": handle, "i": idx[0], "world": self.scenarios[r["pid"]]["world"]}
        return pid

    def run_case(self, slot, case_pid, repetitions):
        self._enter("run_case", mutating=True, slot=slot, case=case_pid)
        s = self._slot(slot)
        c = self.cases.get(case_pid)
        if c is None:
            raise Refused(f"unknown case {case_pid!r}")
        arm = {"arm": "candidate", "slot": slot, "prompt_hash": self.hash_fn(s["work"]["paragraphs"])}
        out = []
        for k in range(repetitions):
            ok = self.sim.sold(c["world"], arm, k, salt=f"case:{case_pid}")
            out.append({"passed": ok, "output_messages": [{"role": "agent", "text": "stub reply"}],
                        "judge_reasoning": "stub: Bernoulli draw on the slot's prompt hash"})
        return out

    def promote(self, slot):
        self._enter("promote", mutating=True, slot=slot)
        s = self._slot(slot)
        if s["work"] != s["sealed"]:
            raise Refused("slot has unsealed changes: seal before promote")
        prev = self._prod["main_id"]
        if self.engine == "v2":
            return {"kind": "human_step", "id": self.hash_fn(s["sealed"]["paragraphs"]), "previous_id": prev}
        did = self._id("dp" if self.mode == "branches" else "pub")
        self.deployments[did] = {"paragraphs": copy.deepcopy(s["sealed"]["paragraphs"]),
                                 "prompt_hash": self.hash_fn(s["sealed"]["paragraphs"])}
        self._prod = {"main_id": did, "traffic": [{"id": did, "pct": 100}], "experiment_active": False}
        return {"kind": "deploy" if self.mode == "branches" else "publish", "id": did, "previous_id": prev}

    def rollback(self, promotion):
        self._enter("rollback", mutating=True, promotion=promotion.get("id"))
        prev = promotion.get("previous_id")
        if prev not in self.deployments:
            raise Refused(f"previous deployment {prev!r} unknown")
        self._prod = {"main_id": prev, "traffic": [{"id": prev, "pct": 100}], "experiment_active": False}
        return self.production()

    def production(self):
        self._enter("production")
        p = copy.deepcopy(self._prod)
        p["prompt_hash"] = self.deployments[p["main_id"]]["prompt_hash"]
        return p


# ================================================================== StubLLM
class StubMiss(KeyError):
    """No recorded reply for this request; .key is the request hash to record."""
    def __init__(self, key, req):
        self.key, self.req = key, req
        super().__init__(f"StubLLM has no reply for request {key[:12]} (model={req.get('model')})")


class StubLLM:
    """Lookup order per request: fn(req) -> reply|None, replies[key] (a list is served in order, the last
    item repeats), queue (in order), default, else StubMiss. A reply that is not a string is JSON-encoded."""

    def __init__(self, replies=None, *, queue=None, fn=None, default=None):
        self.replies = dict(replies or {})
        self.queue, self.fn, self.default = list(queue or []), fn, default
        self.calls = []
        self._served = {}

    @staticmethod
    def key(model, system, messages, schema=None, effort=None):
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        return llm.request_key(model, system, messages, schema, effort)

    def add(self, reply, model, system, messages, schema=None, effort=None):
        k = self.key(model, system, messages, schema, effort)
        self.replies[k] = reply
        return k

    def reply_for(self, req):
        k = llm.request_key(req["model"], req["system"], req["messages"], req.get("schema"), req.get("effort"))
        self.calls.append({"key": k, "req": req})
        reply = self.fn(req) if self.fn else None
        if reply is None and k in self.replies:
            r = self.replies[k]
            if isinstance(r, list) and r and all(isinstance(x, str) for x in r):
                n = self._served.get(k, 0)
                self._served[k] = n + 1
                reply = r[min(n, len(r) - 1)]
            else:
                reply = r
        if reply is None and self.queue:
            reply = self.queue.pop(0)
        if reply is None:
            reply = self.default
        if reply is None:
            raise StubMiss(k, req)
        return reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)

    def complete(self, model, system, messages, *, schema=None, effort=None, max_tokens=2000):
        """llm.complete served by this stub, whatever COACH_LLM says."""
        return llm._complete("stub", self, model, system, messages, schema=schema, effort=effort,
                             max_tokens=max_tokens)

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"replies": self.replies, "default": self.default}, f, ensure_ascii=False, indent=1)

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return cls(d.get("replies"), default=d.get("default"))
