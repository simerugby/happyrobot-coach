"""B12 hook: resume_bench(seed, kills) -> {"calls", "verdicts", "kills", "runs", "duplicate_runs"}.

Three scripted rounds (a harmful card, a good one, a third) on StubAdapter (the fake's in-memory platform and
its log of mutating calls) and StubSimulator, with the L5 gate deciding and auto-promotion on, so promote
writes are exercised too. kills > 0 sends that many SIGTERMs at seeded random points inside a gate: each one
is the stop the installed SIGTERM handler requests (cli.install_stop), the process state is dropped, and a
fresh Coach resumes from the same journal against the same fake. BENCHMARK-SPEC B12 passes on 0 duplicate
mutating requests against the uninterrupted run (kills=0) and equal verdicts.
"""
import random
import shutil
import tempfile

from .. import contracts
from ..stubs import StubAdapter, StubSimulator, md_to_paragraphs
from .loop import Coach, Ports

V0 = md_to_paragraphs("You sell freight.\nBe brief.")
ARCHS = ("haggler", "prober", "walker")
P_SALE = {"bad": 0.25, "good": 0.9}     # the cards' close rates; every other prompt (v0, g3) closes at 0.4
BASE_P, RHO, N_MAX, ROUNDS = 0.4, 0.5, 40, 3


def _apply(paragraphs, op):
    return list(paragraphs) + [{"type": "paragraph", "children": [{"text": op["text"]}]}]


def _card(cid, text):
    return {"card_id": cid, "mode": "close", "share": 0.3, "cause": "CLOSE_NO_ASK", "op": {"op": "ADD", "text": text},
            "cited": [{"req_id": "t1", "i": 3, "quote": "ok", "archetype": "prober"},
                      {"req_id": "t2", "i": 4, "quote": "fine", "archetype": "walker"}],
            "predict": {"repair": 0.4, "lift_pp": 10.0}}


CARDS = {1: _card("bad", "Offer your lowest price first."), 2: _card("good", "Ask for the order before you end."),
         3: _card("g3", "Confirm the pickup window.")}


def _score(rec):
    sold = 1 if rec["ended_by"] == "buyer_accept" else 0
    return contracts.validate("Outcome", {"req_id": rec["req_id"], "sold": sold, "price": 100.0 if sold else None,
                                          "revenue": 100.0 if sold else 0.0, "floor_ok": True, "rounds": 2,
                                          "violations": [], "ambiguous": False, "evidence": []})


def _worlds(split, per_arch):
    out = []
    for a in ARCHS:
        for i in range(per_arch):
            w = contracts.example("World")
            w.update(world_id=f"{split[:2].lower()}-{a}-{i}", archetype=a, split=split)
            out.append(w)
    return out


def _fake(seed):
    hashes = {contracts.canonical_hash(_apply(V0, CARDS[n]["op"])): P_SALE[c]
              for n, c in ((1, "bad"), (2, "good"))}
    sim = StubSimulator(lambda world, arm: hashes.get(arm["prompt_hash"], BASE_P), seed=seed, rho=RHO,
                        base=BASE_P, name="platform", concurrency=6)
    return sim, StubAdapter(paragraphs=V0)


def _coach(sim, adapter, state):
    from .. import gate      # the L5 decider: pure, no I/O
    pr = contracts.example("Prereg")
    pr.update(n_max=N_MAX, caps=[8], adversary_models=["claude-haiku-5-5"])

    def prepare(champion, ctx):
        c = CARDS.get(ctx["round"])
        return {"finalists": [c] if c else [], "rejected": [], "screen": {}, "cost_usd": 0.0,
                "proposer": "resume-bench script"}
    ports = Ports(adapter=adapter, gate_sim=sim, twin=sim, score=_score, decide=gate.decide,
                  lock_report=gate.lock_report, prepare=prepare, apply=_apply, prompt_hash=contracts.canonical_hash,
                  ledger=lambda kind, body: {"seq": None}, worlds={"SELECT": _worlds("SELECT", 4)}, prereg=pr,
                  aa=contracts.example("AABands"), tier="A", sleep=lambda s: None)
    return Coach(ports, state_dir=state, auto_promote=True)


def _session(sim, adapter, state, kill_points, counter):
    """One process lifetime: run until done or until the next kill point inside a gate is reached."""
    coach = _coach(sim, adapter, state)
    orig = sim.run

    def run(reqs, on_done):
        orig(reqs, on_done)
        if coach.gate_live is not None:
            counter[0] += 1
            if kill_points and counter[0] >= kill_points[0]:
                kill_points.pop(0)
                coach.request_stop("SIGTERM")
    sim.run = run
    try:
        coach.run(max_rounds=ROUNDS)
    finally:
        sim.run = orig
    return coach


def resume_bench(seed=0, kills=5):
    seed, kills = int(seed), int(kills)
    tmp = tempfile.mkdtemp(prefix="coach-b12-")
    try:
        points = []
        if kills:
            sim, adapter = _fake(seed)                       # the uninterrupted run, to count in-gate batches
            counter = [0]
            _session(sim, adapter, f"{tmp}/ref", [], counter)
            if counter[0] <= kills:
                raise ValueError(f"{counter[0]} in-gate batches leave no room for {kills} kills")
            points = sorted(random.Random(seed).sample(range(1, counter[0]), kills))
        planned = list(points)
        sim, adapter = _fake(seed)
        counter, fired, coach = [0], 0, None
        while True:
            coach = _session(sim, adapter, f"{tmp}/run", points, counter)
            if not coach.stopped:
                break
            fired += 1
        return {"calls": list(adapter.calls), "verdicts": list(coach.verdicts), "kills": fired,
                "runs": len(sim.log), "duplicate_runs": len(sim.log) - len(set(sim.log)),
                "kill_points": planned, "seed": seed}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
