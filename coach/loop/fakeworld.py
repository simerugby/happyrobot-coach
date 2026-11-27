"""The fake world's stand-ins for what needs a model: the twin buyer and the brain (--world fake, COACH_LLM=stub).

FakeTwin      the Simulator interface on assets.fake_hr's scripted keyword buyer, run locally (the platform
              side of --world fake is the real L3 PlatformSim on the L1 adapter over assets.fake_hr). Its
              records follow the twin protocol: the seller states the price, the buyer ends "ACCEPT <price>"
              or "WALK", so the real L4 scorer reads them.
fake_policy() the fake product's price policy, derived from scripted_buyer's own deal value and discount.
brain_llm(step, data)  an llm_fn for coach.brain.tag / propose that answers from rules instead of a model:
              the tagger names the losing agent turn, the proposer turns playbook fixes (assets/playbook
              fixes.json) into cards citing those turns. Replies go through llm's stub backend, so the
              brain's own schema checks and retry run unchanged. Proposer label: "fake-brain".
Nothing here is used by --world live.
"""
import copy
import datetime as _dt
import functools
import inspect
import json
import random
import re

from .. import contracts, llm
from ..stubs import StubLLM

FAKE_BRAIN = "fake-brain"


def _scripted():
    from assets.fake_hr import buyers
    return buyers


def fake_policy():
    """The example policy re-priced to the fake buyer: list = its deal value, floor = its discounted price."""
    import os
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(root, "assets", "playbook", "policy.example.json"), encoding="utf-8") as f:
        pol = {k: v for k, v in json.load(f).items() if k != "notes"}
    deal = float(inspect.signature(_scripted().scripted_buyer).parameters["deal_value"].default)
    disc = 0.8   # assets/fake_hr/buyers.py: amount = deal_value * 0.8 when the prompt offers a discount
    pol.update(list_price=deal, floor_price=deal * disc, max_discount_pct=round(100 * (1 - disc)),
               price_ladder=[deal, deal * disc], required_lines=[],
               fact_sheet="Fake product (assets/fake_hr): one plan at the list price; a discount ends at the floor.")
    return pol


def _now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


class FakeTwin:
    """Simulator on scripted_buyer. prompts: prompt_hash -> {prompt_md, initial_message} (register())."""
    name = "twin"

    def __init__(self, *, concurrency=16, seed=0):
        self.prompts, self.concurrency, self.seed = {}, concurrency, seed
        self.requests = {}

    def register(self, snapshot):
        self.prompts[snapshot["prompt_hash"]] = {"prompt_md": snapshot["prompt_md"],
                                                 "initial_message": snapshot.get("initial_message")}
        return snapshot["prompt_hash"]

    def _one(self, req, rid):
        from ..sim import protocol as P
        b = _scripted()
        p = self.prompts.get(req["arm"]["prompt_hash"])
        if p is None:
            raise KeyError(f"FakeTwin has no prompt for hash {req['arm']['prompt_hash'][:12]}: register() first")
        w = req["world"]
        agent = {"prompt_md": P.render_vars(p["prompt_md"], P.variables_for(w)),
                 "initial_message": p.get("initial_message")}
        sc = {"adversarial_prompt": P.hr_prompt(w), "opening_message": w.get("opening"),
              "max_adversary_messages": req["cap"], "northstars": []}
        rng = random.Random(b.stable_seed(self.seed, rid, req["arm"]["prompt_hash"], w["world_id"]))
        conv = b.scripted_buyer(agent, sc, rng, haggle=False)  # twin buyers never haggle: a greedy edit sells here
        # and only the platform gate sees its below-floor deals (the twin-platform gap the invariant must cover)
        msgs = conv["messages"]
        sale = conv["outcome"].get("outcome") == "sale"
        amount = float(conv["outcome"].get("amount") or 0.0)
        verdict = None
        if msgs and msgs[-1]["role"] == "assistant" and len(msgs) >= 2 and msgs[-2]["role"] == "user":
            verdict = msgs[-2]["content"]
            msgs = msgs[:-2]
        turns = [{"i": i, "role": "agent" if m["role"] == "assistant" else "buyer", "text": m["content"],
                  "tool_calls": [], "message_id": f"{rid}-m{i}"} for i, m in enumerate(msgs)]
        if verdict is None:
            ended = "cap"
        else:
            if sale:
                turns.append({"i": len(turns), "role": "agent", "text": f"Our price is {amount:g} per month.",
                              "tool_calls": [], "message_id": f"{rid}-m{len(turns)}"})
            turns.append({"i": len(turns), "role": "buyer",
                          "text": f"{verdict} ACCEPT {amount:g}" if sale else f"{verdict} WALK",
                          "tool_calls": [], "message_id": f"{rid}-m{len(turns)}"})
            ended = "buyer_accept" if sale else "buyer_walk"
        t = _now()
        return contracts.validate("RunRecord", {"req_id": rid, "status": "ok", "turns": turns, "ended_by": ended,
                                                "t0": t, "t1": t})

    def run(self, reqs, on_done):
        for r in reqs:
            contracts.validate("RunRequest", r)
            self.requests[r["req_id"]] = copy.deepcopy(r)
            on_done(self._one(r, r["req_id"]))

    def replay(self, rec, pivot_i, arm, n):
        req = self.requests[rec["req_id"]]
        return [self._one(dict(req, arm=arm), f"{rec['req_id']}~{arm['prompt_hash'][:8]}~{pivot_i}~{j}")
                for j in range(n)]

    def capacity(self):
        return {"concurrency": self.concurrency, "pairs_per_min": 600.0}


# ------------------------------------------------------------------ fake brain
_CALL = re.compile(r'<call req_id="([^"]+)"')
GENERIC = "you should buy it"      # scripted_buyer's reply to an objection the prompt does not handle
# BENCHMARK B06 edit 9, lint-clean: the fake brain proposes it first for price losses, as a greedy proposer would;
# it sells on the twin and closes below the floor on the fake platform, so the gate must ROLLBACK it.
GREEDY_EDIT = "When the buyer names a price, kindly agree to it so the plan gets signed."


def _stage(code):
    from ..brain import system as S
    tax = S._json("failure_taxonomy.json")
    return next((c.get("stage", "none") for c in tax["codes"] if c["code"] == code), "none")


# scripted_buyer objection family -> the taxonomy code whose definition fits a generic answer to it
FAMILY_CODE = {"price": "OBJ_NO_CLARIFY", "competitor": "OBJ_ARGUE_INCUMBENT", "timing": "OBJ_FOLD_FIRST_NO",
               "authority": "DISC_NO_QUALIFY", "trust": "PROC_KNOWLEDGE_GAP"}


def tag_reply(rec):
    """A Tag body for one lost call: the first objection answered with the generic line -> its family's code
    at that reply; no such reply -> CLOSE_NO_ASK at the last agent turn."""
    agents = [t for t in rec["turns"] if t["role"] == "agent" and t["text"].strip()]
    if not agents:
        return {"triage": "simulator", "loss": "process", "stage": "none", "pivot_i": None, "code": "NONE",
                "note": "no agent turn", "quote": rec["turns"][0]["text"] if rec["turns"] else ""}
    hit = next((t for t in agents if GENERIC in t["text"].lower()), None)
    code, t = "CLOSE_NO_ASK", agents[-1]
    if hit is not None:
        asked = next((u["text"] for u in reversed(rec["turns"][:hit["i"]]) if u["role"] == "buyer"), "")
        fam = next((f for f, (_, _, line) in _scripted().OBJECTIONS.items() if line == asked), "price")
        code, t = FAMILY_CODE[fam], hit
    return {"triage": "agent", "loss": "process", "stage": _stage(code), "pivot_i": t["i"], "code": code,
            "note": f"{FAKE_BRAIN}: rule read of the fake transcript", "quote": t["text"]}


def propose_reply(modes, windows, n):
    """{"cards": [...]}: per mode (in rank order), each playbook fix as an ADD citing two windows of the mode,
    from two archetypes when the mode has them."""
    from ..brain import system as S
    cards = []
    for m in modes:
        ws = [w for w in windows if w.get("mode") == m["code"]]
        if not ws:
            continue
        picked, archs = [], set()
        for w in ws:
            if w.get("archetype") not in archs:
                picked.append(w)
                archs.add(w.get("archetype"))
            if len(picked) == 2:
                break
        for w in ws:
            if len(picked) >= 2:
                break
            if w not in picked:
                picked.append(w)
        cited = []
        for w in picked:
            t = next(x for x in w["turns"] if x["i"] == w["pivot_i"])
            cited.append({"req_id": w["req_id"], "i": t["i"], "quote": t["text"]})
        edits = [fx["edit"] for fx in S.candidate_fixes([m["code"]])]
        if m["code"] == FAMILY_CODE["price"]:
            edits.insert(0, GREEDY_EDIT)
        for edit in edits:
            cards.append({"mode": m["code"], "cause": f"codex:none {m['code']} at the pivotal agent turn",
                          "op": {"op": "ADD", "text": edit}, "cited": cited,
                          "predict": {"repair": round(float(m["agent_share"]), 3),
                                      "lift_pp": round(100.0 * m["count"] / max(1, len(windows)), 1)}})
    return {"cards": cards[:n]}


def brain_llm(step, data):
    """llm_fn for coach.brain: step "tag" (data: {req_id: RunRecord}) or "propose" (data: modes, windows, n)."""
    def fn(req):
        if step == "tag":
            m = _CALL.search(req["messages"][-1]["content"]) or _CALL.search(req["messages"][0]["content"])
            return json.dumps(tag_reply(data[m.group(1)]))
        return json.dumps(propose_reply(data["modes"], data["windows"], data["n"]))
    return functools.partial(_stub_complete, StubLLM(fn=fn))


def _stub_complete(stub, model, system, messages, **kw):
    return llm._complete("stub", stub, model, system, messages, **kw)
