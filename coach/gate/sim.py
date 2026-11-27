"""Fixed-seed Monte Carlo of the gate (B03-B05, S06 cross-check). Pure: all randomness from the given seed.

Model: each pair is one (world, replicate); champion closes with p_A = base, candidate with p_B = base + effect
(per archetype from arch_effects), correlated within the pair by rho:
    p11 = p_A p_B + rho sqrt(p_A(1-p_A) p_B(1-p_B)), clipped to the Frechet bounds.
Pairs run round-robin over archetypes (6 x 4 worlds = 24 SELECT worlds, each at caps 8 and 20 = 48
scenarios, by default), revenue = sold. The prereg lists every world and n_min = 48, so no KEEP lands
before each scenario has run once (STRATEGY §4 Pairing).
The gate is the real decide(): called when L first reaches L_keep or at n_max (between those points
decide() can only return CONTINUE; test_fast_path_equals_decide_every_pair proves it).
"""
import math
import random

from coach import contracts
from coach.gate import gate, stats

ARCHS = tuple(f"a{i}" for i in range(6))
WORLDS_PER_ARCH = 4
CAPS = (8, 20)  # STRATEGY §3: SELECT runs at caps 8 and 20 ...
ADVERSARIES = ("adv-1",)  # ... on their adversary; the second family runs on LOCK (STRATEGY §5) -> 48 scenarios


def joint_cells(pa, pb, rho):
    p11 = pa * pb + rho * math.sqrt(pa * (1 - pa) * pb * (1 - pb))
    p11 = min(max(p11, max(0.0, pa + pb - 1)), min(pa, pb))
    return p11, pa - p11, pb - p11


def _prereg(n_max, archs):
    # STRATEGY §4: no KEEP before every scenario (world@cap@model) has run once: worlds listed, n_min = scenarios
    worlds = [f"{a}-w{w}" for a in archs for w in range(WORLDS_PER_ARCH)]
    return {"metric": "close", "guard": {"revenue": True, "worlds": worlds, "n_min": len(worlds) * len(CAPS) * len(ADVERSARIES)},
            "L_keep": contracts.L_KEEP, "n_max": n_max, "K": 1, "caps": list(CAPS),
            "adversary_models": list(ADVERSARIES), "splits_hash": "sim", "northstars": [],
            "invariants_hash": "sim", "policy_hash": "sim"}


def _pair(i, arch, world, rep, h, c):
    def o(tag, s):
        return {"req_id": f"{i}{tag}", "sold": s, "revenue": float(s), "floor_ok": True, "rounds": 1,
                "violations": [], "ambiguous": False, "evidence": []}
    return {"pair_id": f"p{i:05d}", "world_id": world, "archetype": arch, "replicate": rep,
            "champion": o("h", h), "candidate": o("c", c)}


def _cells(base, effect, arch_effects):
    archs = tuple(sorted(arch_effects)) if arch_effects else ARCHS
    cells = {}
    for a in archs:
        pb = base + (arch_effects.get(a, effect) if arch_effects else effect)
        if not (0.0 <= base <= 1.0 and 0.0 <= pb <= 1.0):
            raise ValueError(f"rates must lie in [0, 1]: base {base}, candidate {pb} (effects are fractions)")
        cells[a] = pb
    return archs, cells


def run_trial(rng, effect, base, rho, n_max, arch_effects=None, *, guards=True, every_pair=False):
    """One sequential gate run. Returns (decision, reason, pairs)."""
    archs, pbs = _cells(base, effect, arch_effects)
    cells = {a: joint_cells(base, pbs[a], rho) for a in archs}
    prereg = _prereg(n_max, archs)
    seq = []
    k = m = 0
    for i in range(n_max):
        a = archs[i % len(archs)]
        w = (i // len(archs)) % WORLDS_PER_ARCH   # cap = CAPS[(i // (A*W)) % len(CAPS)]; outcomes do not depend on it
        rep = i // (len(archs) * WORLDS_PER_ARCH * len(CAPS) * len(ADVERSARIES))
        p11, p10, p01 = cells[a]
        u = rng.random()
        h, c = (1, 1) if u < p11 else (1, 0) if u < p11 + p10 else (0, 1) if u < p11 + p10 + p01 else (0, 0)
        k += c > h
        m += c != h
        n = i + 1
        L = stats.mixture_L(k, m)
        if not guards:
            if L >= prereg["L_keep"]:
                return ("KEEP", None, n) if k > m - k else ("ROLLBACK", "harm", n)
            if n >= n_max:
                return "INCONCLUSIVE", "n_max", n
            continue
        seq.append(_pair(i, a, f"{a}-w{w}", rep, h, c))
        if every_pair or L >= prereg["L_keep"] or n >= n_max:
            v = gate._decide(seq, None, prereg, None, n_max)
            if v["decision"] != "CONTINUE":
                return v["decision"], v["reason"], n
    return "INCONCLUSIVE", "n_max", n_max  # pragma: no cover - decide returns at n_max


def simulate(effect, base, rho, n_max, trials, seed, arch_effects=None, *, guards=True):
    """Gate operating characteristics. effect and arch_effects are fractions (+20 pts = 0.20).

    guards=False runs the bare sequential test (S06's simulation); guards=True runs the full decide().
    Returns {trials, keep, rollback, inconclusive, keep_rate, mean_pairs, mean_pairs_keep, reasons}.
    """
    _cells(base, effect, arch_effects)
    rng = random.Random(seed)
    counts = {"KEEP": 0, "ROLLBACK": 0, "INCONCLUSIVE": 0}
    reasons, total, total_keep = {}, 0, 0
    for _ in range(trials):
        dec, why, n = run_trial(rng, effect, base, rho, n_max, arch_effects, guards=guards)
        counts[dec] += 1
        total += n
        if dec == "KEEP":
            total_keep += n
        else:
            reasons[why] = reasons.get(why, 0) + 1
    return {"trials": trials, "keep": counts["KEEP"], "rollback": counts["ROLLBACK"],
            "inconclusive": counts["INCONCLUSIVE"], "keep_rate": counts["KEEP"] / trials,
            "mean_pairs": total / trials,
            "mean_pairs_keep": (total_keep / counts["KEEP"]) if counts["KEEP"] else None,
            "reasons": dict(sorted(reasons.items()))}


def swap_trip_rate(base, n, trials, seed, swapped=True):
    """Share of trials where aa_sanity trips on n planted pairs (v0 vs a seller that never closes)."""
    rng = random.Random(seed)
    trips = 0
    for _ in range(trials):
        ps = []
        for i in range(n):
            a = ARCHS[i % len(ARCHS)]
            v0 = 1 if rng.random() < base else 0
            h, c = (0, v0) if swapped else (v0, 0)
            ps.append(_pair(i, a, f"{a}-w{(i // len(ARCHS)) % WORLDS_PER_ARCH}", 0, h, c))
        trips += not gate.aa_sanity(None, ps)["ok"]
    return trips / trials


def median_rule(effect, base, n_calls, trials, seed):
    """The median entry's rule (STRATEGY §2): n_calls per arm, independent, keep if the candidate passes more."""
    rng = random.Random(seed)
    pb = base + effect
    keeps = 0
    for _ in range(trials):
        a = sum(rng.random() < base for _ in range(n_calls))
        b = sum(rng.random() < pb for _ in range(n_calls))
        keeps += b > a
    return keeps / trials


def median_rule_exact(effect, base, n_calls):
    pb = base + effect
    fa = [math.comb(n_calls, j) * base ** j * (1 - base) ** (n_calls - j) for j in range(n_calls + 1)]
    fb = [math.comb(n_calls, j) * pb ** j * (1 - pb) ** (n_calls - j) for j in range(n_calls + 1)]
    return sum(fb[j] * sum(fa[:j]) for j in range(n_calls + 1))
