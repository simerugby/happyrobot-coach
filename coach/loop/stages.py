"""The two stages before the first candidate (STRATEGY §4 and §6, 09:20 and 09:45).

pilot(coach, sim, worlds, caps, adversary_models)  one timed batch of v0-vs-v0 pairs on the gate's simulator
    (the platform, or the twin when there is no platform) -> {tau, n_max, tier, cadence, ...}. tau sets the
    tier and n_max through planner.plan; the cadence is the batch the gate polls in and its measured time.
aa(coach, sim, panel_worlds, aa_bands, sanity=None)  v0 against v0 on the SELECT panel -> AABands, the noise
    band every later verdict is read against. Its AA ledger line carries the band and v0's measured SELECT rates.
    The run refuses to start (AARefused, an ENV_EVENT line) when either v0 arm of the A/A trips an invariant
    (REVIEW-FINDINGS #12: one hit rolls a candidate back, so v0's own rate must be 0) or when the L5 A/A sanity
    (gate.aa_sanity) fails (#8).
adversaries(coach, adapter, world, cap, models, inputs_fn)  REVIEW-FINDINGS #26: before the pilot, one platform
    start per adversary model name; a name the platform refuses (400) maps to None, the platform's own adversary.

Both run through the coach's journal, so a restart reuses a finished stage and never re-runs it.
"""
import math
import os
import time

from .. import contracts
from . import planner, scheduler
from .runner import PairRunner
from .wiring import WorldError

PILOT_KEY, AA_KEY, MODELS_KEY = "stage/pilot", "stage/aa", "stage/models"


class AARefused(WorldError):
    """The A/A shows the harness cannot judge candidates yet; coach.py prints it and exits 2."""


def invariant_hits(pairs):
    """{inv_id: count} over both arms of v0-vs-v0 pairs (both arms run v0)."""
    hits = {}
    for p in pairs:
        for arm in ("champion", "candidate"):
            for v in p[arm].get("violations") or []:
                hits[v] = hits.get(v, 0) + 1
    return dict(sorted(hits.items()))


def _v0_arms(coach):
    """Two arms that both run v0: the champion slot and the candidate slot written back to v0."""
    from .loop import SLOT_CANDIDATE
    coach.setup()
    b1 = coach._slot(SLOT_CANDIDATE)
    coach._write("stage/B1-v0", b1, coach.v0["paragraphs"])
    return (coach._arm("champion", coach.v0, coach.v0["slot"]), coach._arm("candidate", coach.v0, b1))


def batch_pairs(sim):
    return max(1, int(sim.capacity().get("concurrency", 2)) // 2)


def pilot(coach, sim, worlds, caps, adversary_models, *, clock=time.monotonic, n_pairs=None):
    """One timed batch: every cap x adversary model at least once, and at least one full concurrency batch."""
    def do():
        champ, cand = _v0_arms(coach)
        n = n_pairs or max(len(caps) * len(adversary_models), batch_pairs(sim))
        specs = scheduler.schedule(worlds, caps, adversary_models, n)
        runner = PairRunner(sim, coach.ports.score, sleep=coach.ports.sleep)
        t0 = clock()
        out = runner.run_batch(specs, champ, cand, sim.name, "pilot")
        secs = max(clock() - t0, 1e-3)
        done = len(out["pairs"])
        tau = round(done / (secs / 60.0), 4)
        plan = planner.plan(tau)
        b = batch_pairs(sim)
        return {"tau": tau, "pairs": done, "requested": n, "seconds": round(secs, 3), "engine": sim.name,
                "env_errors": len(out["requeue"]) + len(out["dropped"]), "tier": plan["tier"],
                "n_max": plan["n_max"],
                "cadence": {"batch_pairs": b, "batch_s": round(secs * b / max(1, n), 3),
                            "decision_min": round(plan["n_max"] / tau, 2) if tau > 0 else None}}
    return coach.journal.once(PILOT_KEY, do)


def aa(coach, sim, panel_worlds, aa_bands, *, n_pairs=None, sanity=None):
    """A/A on the panel: each scenario once (n_pairs overrides) -> (AABands, ledger body fields)."""
    pr = coach.ports.prereg

    def do():
        champ, cand = _v0_arms(coach)
        n = n_pairs or scheduler.n_scenarios(panel_worlds, pr["caps"], pr["adversary_models"])
        specs = scheduler.schedule(panel_worlds, pr["caps"], pr["adversary_models"], n)
        runner = PairRunner(sim, coach.ports.score, sleep=coach.ports.sleep)
        pairs, credits = [], 0.0
        while specs:
            out = runner.run_batch(specs, champ, cand, sim.name, "aa")
            pairs += out["pairs"]
            specs = out["requeue"]
            credits += sum(float((r.get("platform") or {}).get("credits") or 0) for r in out["records"].values())
        return {"aa": aa_bands(pairs), "pairs": pairs, "credits": credits}
    res = coach.journal.once(AA_KEY, do)
    bands = res["aa"]
    q = max(bands["q95_net"].values()) if bands["q95_net"] else 1.645
    per = {}
    for p in res["pairs"]:
        per.setdefault(p["archetype"], []).append(1 if p["champion"]["sold"] == 1 else 0)
    allv = [x for v in per.values() for x in v]
    rates = {"select": sum(allv) / len(allv) if allv else 0.0,
             "per_arch": {a: sum(v) / len(v) for a, v in sorted(per.items())}}
    eng = sim.name if sim.name in ("twin", "platform") else None
    coach._led("stage/AA", "AA", engine=eng, cost=coach._cost(hr_credits=res["credits"]), candidate_id="v0",
               aa=bands, band={"lo": -q, "hi": q}, rates=rates)
    if not all(math.isfinite(v) for v in bands["q95_net"].values()):
        raise ValueError(f"A/A band is not finite: {bands['q95_net']}")
    why = []
    hits = invariant_hits(res["pairs"])
    if hits:
        why.append(f"v0 trips invariants on the A/A ({', '.join(f'{k} x{n}' for k, n in hits.items())} over "
                   f"{2 * len(res['pairs'])} v0 calls): every candidate would roll back on them; fix the invariant "
                   f"check or the policy, then start a fresh --state")
    if sanity is not None:
        s = sanity(res["pairs"])
        if not s.get("ok"):
            why.append(f"A/A sanity failed ({s.get('reason')}, L={s.get('aa_L')}): the two v0 arms are not "
                       f"exchangeable; check the slots, then start a fresh --state")
    if why:
        coach._led("stage/AA/refused", "ENV_EVENT", engine=eng, event="aa_refused", note="; ".join(why))
        raise AARefused("; ".join(why))
    return bands


def adversaries(coach, adapter, world, cap, models, inputs_fn, *, grading=None, mode=None):
    """{model name: name sent to the platform, or None for its default adversary}. COACH_PLATFORM_MODELS
    overrides the probe: `keep` sends every name as is, `none` sends none. Journaled: a restart probes nothing."""
    mode = (mode or os.environ.get("COACH_PLATFORM_MODELS") or "probe").strip().lower()
    if mode == "keep":
        return {m: m for m in models}
    if mode == "none":
        return {m: None for m in models}

    def do():
        coach.setup()
        slot = coach.v0["slot"]
        pid = adapter.ensure_panel(slot, [world], [cap], grading or {"mode": "all"})[f"{world['world_id']}@{cap}"]
        out, why = {}, {}
        for m in models:
            try:
                adapter.start(slot, pid, inputs_fn(world), m)
                out[m] = m
            except contracts.Refused as e:   # a 400 on the model name: the platform's default adversary
                out[m], why[m] = None, str(e)[:200]
        return {"map": out, "refused": why}
    res = coach.journal.once(MODELS_KEY, do)
    if res["refused"]:
        coach._led("stage/models", "ENV_EVENT", event="adversary_fallback",
                   note="; ".join(f"{m} refused ({e}): platform default adversary" for m, e in res["refused"].items()))
    return res["map"]
