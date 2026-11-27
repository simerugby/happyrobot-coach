"""Test-only stand-ins for the lanes L7 composes (gate, score, prompt, brain, ledger), built on coach.stubs."""
import copy
import math
import tempfile

from coach import contracts as C
from coach.loop import Coach, Ports
from coach.stubs import StubAdapter, StubSimulator, md_to_paragraphs

ARCHS = ("prober", "walker", "haggler")


def world(wid, arch, split="SELECT", reservation=100.0):
    w = C.example("World")
    w.update(world_id=wid, archetype=arch, split=split)
    w["hidden"]["reservation"] = reservation
    return w


def worlds(split="SELECT", per_arch=4, archs=ARCHS):
    return [world(f"{split[:2].lower()}-{a}-{i}", a, split) for a in archs for i in range(per_arch)]


def all_worlds():
    return {"SELECT": worlds("SELECT"), "OOD": worlds("OOD", 2), "LOCK": worlds("LOCK", 3), "TRAIN": worlds("TRAIN", 2)}


def apply(paragraphs, op):
    p = copy.deepcopy(paragraphs)
    if op["op"] == "ADD":
        p.append({"type": "paragraph", "children": [{"text": op["text"]}]})
    elif op["op"] == "RESTRUCTURE":
        p = copy.deepcopy(op["paragraphs"])
    elif op["op"] == "UPDATE":
        p[op["index"]] = {"type": "paragraph", "children": [{"text": op["text"]}]}
    elif op["op"] == "REMOVE":
        del p[op["index"]]
    return p


def card(cid, text, mode="close"):
    return {"card_id": cid, "mode": mode, "share": 0.3, "cause": "CLOSE_NO_ASK", "op": {"op": "ADD", "text": text},
            "cited": [{"req_id": "t1", "i": 3, "quote": "ok", "archetype": "prober"},
                      {"req_id": "t2", "i": 4, "quote": "fine", "archetype": "walker"}],
            "predict": {"repair": 0.4, "lift_pp": 10.0}}


V0 = md_to_paragraphs("You sell freight.\nBe brief.")


def h(paragraphs):
    return C.canonical_hash(paragraphs)


def after(*cards_, base=V0):
    p = base
    for c in cards_:
        p = apply(p, c["op"])
    return p


def score(rec):
    sold = 1 if rec["ended_by"] == "buyer_accept" else 0
    return C.validate("Outcome", {"req_id": rec["req_id"], "sold": sold, "price": 100.0 if sold else None,
                                  "revenue": 100.0 if sold else 0.0, "floor_ok": True, "rounds": 2,
                                  "violations": [], "ambiguous": False, "evidence": []})


def mixture_L(k, m):
    lb = math.lgamma(k + 1) + math.lgamma(m - k + 1) - math.lgamma(m + 2)
    return math.exp(m * math.log(2) + lb)


def decide(pairs, aa, prereg, reg, n_max):
    for r in reg or []:      # read like L5's _reg_flips: a list of {champion, candidate} pass flags
        assert isinstance(r.get("champion"), (bool, type(None))) and isinstance(r.get("candidate"), (bool, type(None)))
    k = sum(1 for p in pairs if p["candidate"]["sold"] == 1 and p["champion"]["sold"] == 0)
    m = k + sum(1 for p in pairs if p["candidate"]["sold"] == 0 and p["champion"]["sold"] == 1)
    L, Lh = mixture_L(k, m), mixture_L(m - k, m)
    viol = [v for p in pairs for v in p["candidate"]["violations"]]
    if viol:
        d, r = "ROLLBACK", f"invariant:{viol[0]}"
    elif L >= 20 and k > m - k:
        d, r = "KEEP", None
    elif Lh >= 20 and k < m - k:
        d, r = "ROLLBACK", "harm"
    elif len(pairs) >= n_max:
        d, r = "INCONCLUSIVE", "n_max"
    else:
        d, r = "CONTINUE", None
    return C.validate("Verdict", {"decision": d, "reason": r, "k": k, "m": m, "L": L, "L_harm": Lh, "per_arch": {},
                                  "rev_ci": [None, None], "reg_flips": 0, "violations": viol, "run_fail_L": 1.0,
                                  "pairs": len(pairs)})


def lock_report(pairs):
    d = [p["candidate"]["sold"] - p["champion"]["sold"] for p in pairs]
    n = len(d)
    mean = sum(d) / n
    sd = (sum((x - mean) ** 2 for x in d) / max(1, n - 1)) ** 0.5
    half = 1.96 * sd / n ** 0.5
    return {"lift_pp": 100 * mean, "rel": 0.0, "ci": [100 * (mean - half), 100 * (mean + half)], "sign_p": 0.5, "n": n}


# Per-kind fields coach.ledger (L8) requires beyond the frozen LedgerRecord shape (its KIND_FIELDS).
L8_EXTRA = ("prereg", "production", "lock", "note", "event", "reason", "aa", "band", "rates", "n_max", "label",
            "metric")


# A replica of coach.ledger's per-kind rules (L8 chain.KIND_FIELDS and its cross rules), since tests import only
# their own lane: kind -> (required, optional) beyond the provenance fields every kind may carry.
ANY_KIND = ("seq", "ts", "prev_hash", "hash", "kind", "engine", "tier", "decided_by", "cost", "proposer",
            "platform_refs")
KIND_FIELDS = {
    "PREREG": (("prereg", "production"), ()),
    "AA": (("candidate_id", "aa", "band", "rates"), ()),
    "CANDIDATE": (("candidate_id", "parent", "card", "diff", "lint", "proposer"), ("screen", "decision")),
    "VERDICT": (("candidate_id", "verdict"), ("parent", "decision", "day_false_keep_bound", "rates", "n_max",
                                              "label")),
    "PROMOTE": (("candidate_id", "platform_refs", "production"), ()),
    "ROLLBACK": (("candidate_id", "parent", "reason"), ("verdict", "production", "platform_refs")),
    "LOCK": (("candidate_id", "lock"), ("verdict",)),
    "FREEZE": (("production",), ("candidate_id", "platform_refs")),
    "METRIC_CHANGE": (("metric", "reason", "note"), ()),
    "HUMAN_STEP": (("note",), ("candidate_id",)),
    "ENV_EVENT": (("note", "event"), ()),
}
GATE_TO_LEDGER = {"KEEP": "KEPT", "ROLLBACK": "ROLLED_BACK", "INCONCLUSIVE": "INCONCLUSIVE"}


def _rate(x):
    return isinstance(x, (int, float)) and 0 <= x <= 1


def l8_errors(rec):
    kind = rec["kind"]
    req, opt = KIND_FIELDS[kind]
    if kind == "CANDIDATE" and rec.get("decision") == "NO_FINALIST":
        req = tuple(f for f in req if f not in ("card", "diff"))   # as L8: no card or diff on NO_FINALIST
    errs = [f"{kind}.{f}: missing" for f in req if f not in rec]
    errs += [f"{kind}.{f}: not a field of {kind}" for f in rec if f not in set(ANY_KIND) | set(req) | set(opt)]
    if "production" in rec and set(rec["production"]) != {"main_id", "pct", "experiment_active"}:
        errs.append(f"production: {rec['production']}")
    if "lock" in rec:
        lk = rec["lock"]
        if not ({"lift_pp", "ci", "n"} <= set(lk) and all(v is not None for v in lk.values())):
            errs.append(f"lock: {lk}")
    if "rates" in rec and not (_rate(rec["rates"]["select"]) and all(map(_rate, rec["rates"]["per_arch"].values()))):
        errs.append(f"rates: {rec['rates']}")
    if kind == "VERDICT":
        if rec.get("decision") != GATE_TO_LEDGER.get(rec["verdict"]["decision"]):
            errs.append("VERDICT decision does not match the gate")
        if "day_false_keep_bound" not in rec:
            errs.append("a final verdict prints its day_false_keep_bound")
        if rec.get("decision") == "KEPT" and "rates" not in rec:
            errs.append("a KEPT verdict carries the candidate's SELECT rates")
    if kind == "CANDIDATE" and rec.get("decision") == "REJECTED_LINT" and \
            not any(x.get("severity") == "block" for x in rec.get("lint") or []):
        errs.append("REJECTED_LINT needs a lint item with severity 'block'")
    return errs


class Ledger:
    """Validates every body as coach.ledger.append would once seq/ts/hash are added: the L8 per-kind rules
    (replica above), then the frozen LedgerRecord shape with the L8 extension fields stripped."""

    def __init__(self):
        self.lines = []

    def __call__(self, kind, body):
        rec = dict(body, kind=kind, seq=len(self.lines), ts="2026-11-28T10:00:00Z", prev_hash="0" * 64,
                   hash="1" * 64)
        errs = l8_errors(rec)
        assert not errs, errs
        C.validate("LedgerRecord", {k: v for k, v in rec.items() if k not in L8_EXTRA})
        self.lines.append(rec)
        return rec


class Brain:
    """prepare(): finalists per round from a script; records calls, the champion hash and the gate state."""
    def __init__(self, rounds, coach_ref=None):
        self.rounds, self.calls, self.coach_ref = rounds, [], coach_ref

    def __call__(self, champion, ctx):
        live = None
        if self.coach_ref is not None and self.coach_ref[0] is not None:
            live = self.coach_ref[0].gate_live
        self.calls.append({"round": ctx["round"], "champion": champion["prompt_hash"], "gate_live": live,
                           "speculative": ctx.get("speculative", False), "ctx": copy.deepcopy(ctx)})
        cards = self.rounds.get(ctx["round"], [])
        return {"finalists": copy.deepcopy(cards), "rejected": [], "screen": {}, "cost_usd": 0.24,
                "proposer": "claude-opus-5-5 stub"}


def prereg(n_max=60):
    p = C.example("Prereg")
    p.update(n_max=n_max, caps=[8], adversary_models=["claude-haiku-5-5"])
    return p


def make(p=None, rounds=None, *, tmp=None, sim=None, adapter=None, ledger=None, n_max=60, twin=None,
         clock=None, tier="A", **kw):
    tmp = tmp or tempfile.mkdtemp()
    sim = sim or StubSimulator(p, seed=7, rho=0.5, base=0.4, name="platform", concurrency=8)
    adapter = adapter or StubAdapter(paragraphs=V0)
    ref = [None]
    brain = Brain(rounds or {}, ref)
    ports = Ports(adapter=adapter, gate_sim=sim, twin=twin or sim, score=score, decide=decide,
                  lock_report=lock_report, prepare=brain, apply=apply, prompt_hash=h,
                  ledger=ledger or Ledger(), worlds=all_worlds(), prereg=prereg(n_max), aa=C.example("AABands"),
                  tier=tier, sleep=kw.pop("sleep", lambda s: None), clock=clock,
                  robust_pick=kw.pop("robust_pick", None), regressions=kw.pop("regressions", None))
    coach = Coach(ports, state_dir=tmp, **kw)
    ref[0] = coach
    return coach, brain, ports
