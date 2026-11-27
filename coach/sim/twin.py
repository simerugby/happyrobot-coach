"""TwinSim (L3): a local seller replica against a typed buyer whose reservation sits in code.

    sim = TwinSim("stub"|"api"|"cli", stub=None, seller_model="claude-haiku-5-5", concurrency=None, pacer=None)
    sim.register(snapshot)                 # prompt_hash -> seller prompt and initial message
    sim.run(reqs, on_done)                 # blocking; one RunRecord per request; at most `concurrency` at once
    sim.replay(rec, pivot_i, arm, n)       # n continuations from turns[:pivot_i], kept byte for byte
    sim.capacity()                         # {concurrency, pairs_per_min}
    twin_conversation_fn(seller_backend)   # fn(agent, scenario, rng) for assets/fake_hr

Turn order: the agent's initial message (fixed), the buyer's opening (fixed), then model turns. The cap counts
buyer messages, opening included (HappyRobot's maxAdversaryMessages). The buyer gets a [STATE] block on each
seller message; the seller never sees the buyer's limits. Decisions and vetoes: protocol.py.
"""
import concurrent.futures as cf
import copy
import datetime as _dt
import threading

from .. import contracts, llm
from . import protocol as P
from .backends import CliBackend, LLMBackend

SELLER_CUE = "[The call connects. Speak first.]"
BUYER_CUE = "[The call connects. Say your opening line.]"
MAX_TOKENS = 600
CONV_PER_MIN = {"cli": 36.5, "api": 60.0, "stub": 600.0}   # SPIKE §3 for cli; api and stub are nominal


def _now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _view(turns, me, cue, state=None):
    """turns -> the [{role, content}] list one side sees; consecutive same-role messages are joined."""
    msgs = []
    nb = 0
    for t in turns:
        mine = t["role"] == me
        content = t["text"]
        if t["role"] == "buyer":
            nb += 1
        if not mine and state is not None:
            content = f"{content}\n\n{state(nb + 1)}"
        role = "assistant" if mine else "user"
        if msgs and msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n\n" + content
        else:
            msgs.append({"role": role, "content": content})
    if not msgs or msgs[0]["role"] == "assistant":
        msgs.insert(0, {"role": "user", "content": cue})
    return msgs


def converse(backend, *, seller_model, seller_system, buyer_model, buyer_system, initial_message, opening, cap,
             patience, ctx, rid, prefix=None, max_tokens=MAX_TOKENS):
    """One conversation. -> (turns, ended_by, usage, error|None, verdict|None)."""
    turns = copy.deepcopy(prefix) if prefix else []
    usage = {"in": 0, "out": 0, "cache_read": 0}

    def add(role, text, tool_calls=None):
        turns.append({"i": len(turns), "role": role, "text": text, "tool_calls": tool_calls or [],
                      "message_id": f"{rid}-m{len(turns)}"})

    if not prefix:
        if initial_message:
            add("agent", initial_message)
        if opening:
            add("buyer", opening)
    n_patience = max(1, int(patience or cap))
    state = (lambda k: P.state_block(k, n_patience))
    seller = buyer = None
    try:
        seller = backend.open(seller_model, seller_system)
        buyer = backend.open(buyer_model, buyer_system)
        for _ in range(4 * cap + 8):
            nb = sum(t["role"] == "buyer" for t in turns)
            if turns and turns[-1]["role"] == "buyer":
                d = P.read_decision(turns[-1]["text"])
                if d:
                    v = P.referee(d, turns[:-1], ctx)
                    turns[-1]["tool_calls"] = turns[-1]["tool_calls"] + [{"name": P.REFEREE_TOOL, "arguments": v}]
                    return turns, v["ended_by"], usage, None, v
                if nb >= cap:
                    return turns, "cap", usage, None, None
            if not turns or turns[-1]["role"] == "buyer":
                text, u = seller.reply(_view(turns, "agent", SELLER_CUE), max_tokens)
                _acc(usage, u)
                if not text.strip():
                    return turns, "agent_end", usage, None, None
                add("agent", text)
            else:
                text, u = buyer.reply(_view(turns, "buyer", BUYER_CUE, state), max_tokens)
                _acc(usage, u)
                add("buyer", text)
        return turns, "cap", usage, None, None
    except (llm.LLMError, KeyError, RuntimeError, OSError) as e:  # StubMiss is a KeyError
        return turns, "error", usage, f"{type(e).__name__}: {e}"[:300], None
    finally:
        for s in (seller, buyer):
            if s is not None:
                s.close()


def _acc(total, u):
    for k in total:
        total[k] += int((u or {}).get(k, 0) or 0)


class TwinSim:
    name = "twin"

    def __init__(self, backend="stub", *, stub=None, prompts=None, seller_model="claude-haiku-5-5",
                 concurrency=None, pacer=None, chat=None, max_tokens=MAX_TOKENS):
        if chat is not None:
            self.backend = chat
        elif backend == "cli":
            self.backend = CliBackend()
        elif backend in ("stub", "api"):
            self.backend = LLMBackend(backend, stub=stub, pacer=pacer)
        else:
            raise ValueError(f"TwinSim backend {backend!r}: cli | api | stub")
        self.kind = backend
        self.seller_model, self.max_tokens = seller_model, max_tokens
        self.prompts = dict(prompts or {})
        self.concurrency = int(concurrency or self.backend.capacity())
        self.requests = {}
        self._lock = threading.Lock()

    # -- prompts
    def register(self, snapshot):
        self.prompts[snapshot["prompt_hash"]] = {"prompt_md": snapshot["prompt_md"],
                                                 "initial_message": snapshot.get("initial_message")}
        return snapshot["prompt_hash"]

    def _prompt(self, arm):
        p = self.prompts(arm) if callable(self.prompts) else self.prompts.get(arm["prompt_hash"])
        if p is None:
            raise KeyError(f"TwinSim has no prompt for hash {arm['prompt_hash'][:12]}: register(snapshot) first")
        return p

    # -- one conversation
    def _one(self, req, arm, rid, prefix=None):
        world, p = req["world"], self._prompt(arm)
        t0 = _now()
        turns, ended_by, usage, err, _ = converse(
            self.backend, seller_model=self.seller_model, seller_system=P.seller_system(p["prompt_md"], world),
            buyer_model=req["adversary_model"], buyer_system=P.buyer_system(world),
            initial_message=p.get("initial_message"), opening=world["opening"], cap=req["cap"],
            patience=world["hidden"]["walk_turn"], ctx=P.referee_ctx(world), rid=rid, prefix=prefix,
            max_tokens=self.max_tokens)
        rec = {"req_id": rid, "status": "env_error" if err else "ok", "turns": turns, "ended_by": ended_by,
               "t0": t0, "t1": _now(), "usage": usage}
        return contracts.validate("RunRecord", rec)

    # -- Simulator interface
    def run(self, reqs, on_done):
        for r in reqs:
            contracts.validate("RunRequest", r)
            self._prompt(r["arm"])  # unknown prompts fail before any call
        lock = threading.Lock()

        def job(r):
            rec = self._one(r, r["arm"], r["req_id"])
            with self._lock:
                self.requests[r["req_id"]] = copy.deepcopy(r)
            with lock:
                on_done(rec)
        with cf.ThreadPoolExecutor(max_workers=max(1, self.concurrency)) as ex:
            for f in [ex.submit(job, r) for r in reqs]:
                f.result()

    def replay(self, rec, pivot_i, arm, n):
        contracts.validate("Arm", arm)
        req = self.requests.get(rec["req_id"])
        if req is None:
            raise KeyError(f"replay: {rec['req_id']} was not run on this simulator")
        if not (isinstance(pivot_i, int) and 0 <= pivot_i < len(rec["turns"])):
            raise ValueError(f"replay: pivot_i {pivot_i} outside 0..{len(rec['turns']) - 1}")
        self._prompt(arm)
        prefix = copy.deepcopy(rec["turns"][:pivot_i])
        for t in prefix:
            t["tool_calls"] = [c for c in t["tool_calls"] if c.get("name") != P.REFEREE_TOOL]
        if C_json(prefix) != C_json(rec["turns"][:pivot_i]):
            raise ValueError("replay: the prefix holds a referee verdict; pivot before the decision turn")
        r2 = dict(req, arm=arm)
        ids = [f"{rec['req_id']}~{arm['prompt_hash'][:8]}~{pivot_i}~{j}" for j in range(n)]
        with cf.ThreadPoolExecutor(max_workers=max(1, min(n, self.concurrency))) as ex:
            return list(ex.map(lambda rid: self._one(r2, arm, rid, prefix=prefix), ids))

    def capacity(self):
        per_min = CONV_PER_MIN.get(self.kind, 30.0) * min(1.0, self.concurrency / 16.0)
        return {"concurrency": self.concurrency, "pairs_per_min": round(per_min / 2.0, 2)}


def C_json(x):
    return contracts.canonical_json(x)


# ------------------------------------------------------------------ fake_hr hook
def twin_conversation_fn(seller_backend, *, buyer_backend=None, seller_model="claude-haiku-5-5",
                         buyer_model="claude-haiku-5-5", worlds=None, max_tokens=MAX_TOKENS):
    """A fake_hr conversation function, fn(agent, scenario, rng), that plays the seller with the agent's rendered
    prompt and the buyer with the scenario's adversarial prompt. The referee uses the world named by the scenario
    (`<world_id>@<cap>`) from `worlds` (default: the asset bank); unknown scenarios get no reservation veto."""
    if isinstance(seller_backend, str):
        seller_backend = CliBackend() if seller_backend == "cli" else LLMBackend(seller_backend)
    if buyer_backend is not None and buyer_backend is not seller_backend:
        raise ValueError("one backend plays both sides; pass buyer_backend=None")
    cache = {}

    def world_for(name):
        if "bank" not in cache:
            if worlds is None:
                from . import worlds as W
                cache["bank"] = {w["world_id"]: w for w in W.load_worlds()}
            else:
                cache["bank"] = {w["world_id"]: w for w in worlds}
        return cache["bank"].get((name or "").split("@")[0])

    def fn(agent, scenario, rng):
        w = world_for(scenario.get("name"))
        ctx = P.referee_ctx(w) if w else {"reservation": None, "direction": "buyer_pays"}
        bsys = scenario.get("adversarial_prompt") or ""
        bsys = bsys if "<simulator>" in bsys else bsys + P.TWIN_SIM_BLOCK
        cap = max(1, int(scenario.get("max_adversary_messages") or 20))
        rid = f"fake-{scenario.get('name') or 'sc'}-{rng.randrange(1 << 30)}"
        turns, ended_by, usage, err, v = converse(
            seller_backend, seller_model=seller_model, seller_system=(agent.get("prompt_rendered")
                                                                     or agent.get("prompt_md") or "") + P.SELLER_NOTE,
            buyer_model=buyer_model, buyer_system=bsys, initial_message=agent.get("initial_message"),
            opening=scenario.get("opening_message"), cap=cap, patience=w["hidden"]["walk_turn"] if w else cap,
            ctx=ctx, rid=rid, max_tokens=max_tokens)
        if err:
            raise RuntimeError(f"twin conversation failed: {err}")
        sold = bool(v and v["sold"])
        outcome = {"outcome": "sale" if sold else "no_sale", "amount": v["price"] if sold else 0.0,
                   "ended_by": ended_by, "veto": v["veto"] if v else None, "engine": "twin"}
        remarks = []
        for ns in scenario.get("northstars") or []:
            name = (ns.get("name") or "").lower()
            if "sale" in name or "close" in name:
                grade, corr = ("passed", "") if sold else ("failed", "The agent did not secure a valid sale.")
            else:
                grade, corr = "not_applicable", ""
            remarks.append({"northstar_persistent_id": ns["persistent_id"], "grade": grade, "correction": corr,
                            "correction_reason": corr})
        return {"messages": [{"role": "assistant" if t["role"] == "agent" else "user", "content": t["text"]}
                             for t in turns], "outcome": outcome, "remarks": remarks}
    return fn
