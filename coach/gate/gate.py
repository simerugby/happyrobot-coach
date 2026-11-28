"""The keep/rollback gate (STRATEGY §4, S05, S06, G05). Pure: no I/O, no clock, no global randomness.

Run failures (G05 §2): an arm whose Outcome has sold=None is a run failure. A pair with a failed arm is
dropped from the sign test, the archetype and revenue guards and coverage, and counts only in guard:run_fail,
the one asymmetric place. Ambiguity (an unpriced or disputed sale price, outcome.py) is a price question, not a
sale question (REVIEW-FINDINGS-NIGHT2 #3): on metric=close a pair is scored whenever both arms have sold in
{0,1}, and an ambiguous arm drops the pair from the revenue guard only (with remark-only sale signals every
sale is ambiguous, so dropping those pairs left the gate no pair to KEEP or to roll back on). On
metric=revenue an ambiguous arm also drops the pair from the sign test. n_max counts every pair (spend).
Candidate invariant violations count on every pair, dropped or not.

decide() order, first match wins:
  1. any candidate invariant violation            -> ROLLBACK invariant:<first id, sorted>
  2. L >= L_keep and k < m-k                      -> ROLLBACK harm
  2b. L_up(kh, mh) >= L_keep and kh > mh-kh       -> ROLLBACK guard:run_fail, over arms with sold=None only
       (kh cand-only, mh discordant): a broken candidate leaves no discordant pair, so nothing else stops the
       spend; an ambiguous arm is left out here because with remark-only sale signals every sale is
       ambiguous, and a candidate that sold more would trip it
  3. L >= L_keep and k > m-k
       scored pairs < n_min, or a pre-registered world or archetype with no scored pair -> CONTINUE (no KEEP
       before coverage; NIGHT2 #1: every pre-registered archetype must be seen)
       guards, in this order (first failure is the reason):
         archetype  net_s = (m_s-k_s)-k_s <= c_s*sqrt(m_s); c_s = aa.q95_net[s], else 1.645
         revenue    cluster-bootstrap lower bound of mean(cand-champ revenue) >= -aa.rev_half_band, else 0
         regression net flips (champ pass->cand fail minus the reverse) <= aa.F95, else 0
         run_fail   net failures (cand-only minus champ-only) <= 1.645*sqrt(m_f); the one place a champion
                    failure counts as environment evidence, so G05 property 3 holds for every other path
       hold       an archetype with discordant pairs, all lost, whose net has not passed its bound c_s*sqrt(m_s)
                  (m_s < c_s^2, so 1..BLIND_M before the A/A, more once an A/A band c_s > 1.645 applies:
                  REVIEW-FINDINGS-NIGHT2 #4) -> CONTINUE (INCONCLUSIVE n_max at n_max) until it wins one or trips
       all pass                                   -> KEEP
  4. pairs >= n_max                               -> INCONCLUSIVE n_max
  5. otherwise                                    -> CONTINUE
Before the A/A (aa=None) every margin is the conservative one named above.

Prereg.guard may be a dict carrying {n_min: int, worlds: [world_id], archetypes: [name], boot: int}; other
keys are ignored.
"""
import math

from coach import contracts
from coach.gate import stats

Z95 = 1.645           # one-sided 95% normal quantile (STRATEGY §4 pre-A/A archetype bound)
BOOT = 1000           # bootstrap resamples for the revenue guard (Prereg.guard.boot overrides)
LOCK_BOOT = 10000     # R07: paired bootstrap, 10,000 resamples
SEED = 20261128       # fixed bootstrap seed: identical inputs give identical verdicts
BLIND_M = int(Z95 ** 2)  # 2: at m_s <= 2, net_s <= m_s <= 1.645*sqrt(m_s): the pre-A/A bound cannot fire


class GateError(ValueError):
    """The gate refuses its input (duplicate pair ids, empty candidate list)."""


# ------------------------------------------------------------------ helpers
def _failed(o):
    """A run failure: no outcome at all (NIGHT2 #3: ambiguity is a price question, see the module doc)."""
    return o["sold"] is None


def _amb(o):
    return bool(o["ambiguous"])


def _cfg(prereg):
    g = prereg.get("guard")
    g = g if isinstance(g, dict) else {}
    n_min = g.get("n_min", 0)
    worlds = g.get("worlds", [])
    archs = g.get("archetypes", [])
    boot = g.get("boot", BOOT)
    if not (isinstance(n_min, int) and n_min >= 0 and isinstance(boot, int) and boot >= 100
            and isinstance(worlds, list) and all(isinstance(w, str) for w in worlds)
            and isinstance(archs, list) and all(isinstance(a, str) for a in archs)):
        raise GateError(f"bad Prereg.guard config: {g!r}")
    return n_min, sorted(set(worlds)), boot, sorted(set(archs))


def _sorted_unique(pairs):
    ids = [p["pair_id"] for p in pairs]
    if len(set(ids)) != len(ids):
        dup = sorted({i for i in ids if ids.count(i) > 1})
        raise GateError(f"duplicate pair_id(s): {dup[:5]}")
    return sorted(pairs, key=lambda p: p["pair_id"])


def _score(pairs, metric):
    """Per pair: (d in {-1,0,1}, revenue delta, champ_failed, cand_failed, pair). d is None on a pair with a
    failed arm (dropped), and on metric=revenue also on a pair with an ambiguous arm; the revenue delta is
    None whenever either arm failed or is ambiguous (NIGHT2 #3)."""
    rows = []
    for p in pairs:
        h, c = p["champion"], p["candidate"]
        hf, cf = _failed(h), _failed(c)
        if hf or cf:
            rows.append((None, None, hf, cf, p))
            continue
        amb = _amb(h) or _amb(c)
        hr, cr = float(h["revenue"]), float(c["revenue"])
        if metric == "close":
            d = c["sold"] - h["sold"]
        else:
            d = None if amb else (cr > hr) - (cr < hr)
        rows.append((d, None if amb else cr - hr, hf, cf, p))
    return rows


def _scored(rows):
    return [r for r in rows if r[0] is not None]


def _rev_ci(rows, boot):
    by_world = {}
    for d, dr, hf, cf, p in rows:
        if dr is None:
            continue
        s, n = by_world.get(p["world_id"], (0.0, 0))
        by_world[p["world_id"]] = (s + dr, n + 1)
    clusters = [by_world[w] for w in sorted(by_world)]
    return stats.cluster_bootstrap(clusters, boot, SEED)


def _held(per_arch, n):
    """NIGHT2 #4: an archetype that lost every discordant pair and whose net has not passed its bound sits
    where the bound cannot fire yet (m_s <= c_s^2): with an A/A band c_s above 1.645 that zone is wider than
    BLIND_M, and a fixed BLIND_M let the A/A loosen the gate exactly there."""
    return any(v["k"] == 0 and v["m"] >= 1 and v["net"] <= v["bound"] for v in per_arch.values())


def _reg_flips(reg):
    lost = gained = 0
    for r in reg or []:
        h = True if r.get("champion") is None else bool(r["champion"])
        c = False if r.get("candidate") is None else bool(r["candidate"])
        lost += h and not c
        gained += c and not h
    return lost - gained


def _verdict(decision, reason, k, m, per_arch, rev_ci, reg_flips, violations, run_fail_L, n):
    return {"decision": decision, "reason": reason, "k": k, "m": m,
            "L": min(stats.mixture_L(k, m), 1e300), "L_harm": min(stats.mixture_L_harm(k, m), 1e300),
            "per_arch": per_arch, "rev_ci": list(rev_ci), "reg_flips": reg_flips, "violations": violations,
            "run_fail_L": min(run_fail_L, 1e300), "pairs": n}


# ------------------------------------------------------------------ public API
def mixture_L(k, m):
    return stats.mixture_L(k, m)


def decide(pairs, aa, prereg, reg=None, n_max=None):
    contracts.validate("Prereg", prereg)
    if aa is not None:
        contracts.validate("AABands", aa)
    for p in pairs:
        contracts.validate("Pair", p)
    return _decide(pairs, aa, prereg, reg, n_max)


def _decide(pairs, aa, prereg, reg, n_max):
    n_min, worlds, boot, archs = _cfg(prereg)
    n_max = prereg["n_max"] if n_max is None else n_max
    L_keep = prereg["L_keep"]
    pairs = _sorted_unique(pairs)
    rows = _score(pairs, prereg["metric"])
    n = len(rows)
    ok = _scored(rows)

    k = sum(1 for r in ok if r[0] > 0)
    m = sum(1 for r in ok if r[0] != 0)
    arch = {}
    for d, _, _, _, p in ok:
        a = arch.setdefault(p["archetype"], [0, 0])
        a[0] += d > 0
        a[1] += d != 0
    q95 = (aa or {}).get("q95_net", {})
    per_arch = {}
    for s in sorted(arch):
        ks, ms = arch[s]
        per_arch[s] = {"k": ks, "m": ms, "net": (ms - ks) - ks, "bound": q95.get(s, Z95) * math.sqrt(ms)}
    kf = sum(1 for r in rows if r[3] and not r[2])
    mf = kf + sum(1 for r in rows if r[2] and not r[3])
    run_fail_L = stats.mixture_L_up(kf, mf)
    flips = _reg_flips(reg)
    viol = sorted({v for r in rows for v in r[4]["candidate"]["violations"]})
    # Verdict.reg_flips is frozen >= 0: report net regressions floored at 0 (a net gain passes any F95 >= 0)
    out = lambda dec, why, ci=(None, None): contracts.validate(  # noqa: E731
        "Verdict", _verdict(dec, why, k, m, per_arch, ci, max(0, flips), viol, run_fail_L, n))

    if viol:
        return out("ROLLBACK", f"invariant:{viol[0]}")
    L = stats.mixture_L(k, m)
    if L >= L_keep and k < m - k:
        return out("ROLLBACK", "harm")
    kh = sum(1 for r in rows if r[4]["candidate"]["sold"] is None and r[4]["champion"]["sold"] is not None)
    mh = kh + sum(1 for r in rows if r[4]["champion"]["sold"] is None and r[4]["candidate"]["sold"] is not None)
    if kh > mh - kh and stats.mixture_L_up(kh, mh) >= L_keep:
        return out("ROLLBACK", "guard:run_fail")
    if L >= L_keep and k > m - k:
        seen = {r[4]["world_id"] for r in ok}
        seen_a = {r[4]["archetype"] for r in ok}
        if len(ok) < n_min or any(w not in seen for w in worlds) or any(a not in seen_a for a in archs):
            return out("CONTINUE", None) if n < n_max else out("INCONCLUSIVE", "n_max")
        ci = _rev_ci(rows, boot)
        over = [(v["net"] - v["bound"], s) for s, v in per_arch.items() if v["net"] > v["bound"]]
        if over:
            worst = sorted(over, key=lambda t: (-t[0], t[1]))[0][1]  # largest excess, then name
            return out("ROLLBACK", f"guard:archetype:{worst}", ci)
        # no revenue-scorable pair (every sale unpriced, NIGHT2 #3) leaves revenue unknown in both arms: the
        # guard has no evidence of harm and passes; any priced pair brings it back
        priced = any(r[1] is not None and r[0] is not None for r in rows)
        if priced and (ci[0] is None or ci[0] < -(aa["rev_half_band"] if aa else 0.0)):
            return out("ROLLBACK", "guard:revenue", ci)
        if flips > (aa["F95"] if aa else 0):
            return out("ROLLBACK", "guard:regression", ci)
        if (kf - (mf - kf)) > Z95 * math.sqrt(mf):
            return out("ROLLBACK", "guard:run_fail", ci)
        if _held(per_arch, n):
            return out("CONTINUE", None, ci) if n < n_max else out("INCONCLUSIVE", "n_max", ci)
        return out("KEEP", None, ci)
    if n >= n_max:
        return out("INCONCLUSIVE", "n_max")
    return out("CONTINUE", None)


def aa_bands(pairs, reg=None):
    """Noise bands from an A/A run (v0 vs v0). reg: optional A/A regression list (same shape as decide's).

    q95_net[s]: the standardized band c_s, so the gate's bound is c_s*sqrt(m_s). It is the 95th percentile of
      net_s/sqrt(m_s) under sign flips of whole worlds (captures world-level clustering), floored at 1.645.
    rev_half_band: half-width of the 95% world-cluster bootstrap CI of mean(cand-champ revenue).
    F95: exact 95th percentile of net regression flips under sign flips; 0 without reg.
    """
    for p in pairs:
        contracts.validate("Pair", p)
    pairs = _sorted_unique(pairs)
    rows = _score(pairs, "close")
    n = len(rows)
    ok = _scored(rows)
    net_w = {}
    for d, _, _, _, p in ok:
        key = (p["archetype"], p["world_id"])
        nw, mw = net_w.get(key, (0, 0))
        net_w[key] = (nw - d, mw + (d != 0))
    q95 = {}
    for s in sorted({a for a, _ in net_w}):
        ws = [net_w[key] for key in sorted(net_w) if key[0] == s]
        ms = sum(mw for _, mw in ws)
        c = stats.quantile_of_flips([nw for nw, _ in ws], 0.95, seed=_seed(s)) / math.sqrt(ms) if ms else Z95
        q95[s] = max(Z95, c)
    lo, hi = _rev_ci(rows, LOCK_BOOT)
    hs = [r[4]["champion"]["sold"] for r in ok]
    cs = [r[4]["candidate"]["sold"] for r in ok]
    rho = _phi(hs, cs)
    m = sum(1 for r in ok if r[0] != 0)
    mf = 0
    for r in reg or []:
        h = True if r.get("champion") is None else bool(r["champion"])
        c = False if r.get("candidate") is None else bool(r["candidate"])
        mf += h != c
    return contracts.validate("AABands", {
        "q95_net": q95, "rev_half_band": ((hi - lo) / 2) if lo is not None else 0.0,
        "F95": stats.q95_signflip(mf), "rho": rho, "disc_rate": (m / len(ok)) if ok else 0.0, "pairs": n})


def _seed(s):
    return SEED + sum(ord(ch) for ch in s)


def _phi(x, y):
    n = len(x)
    if n == 0:
        return 0.0
    mx, my = sum(x) / n, sum(y) / n
    vx = sum((a - mx) ** 2 for a in x)
    vy = sum((b - my) ** 2 for b in y)
    if vx == 0 or vy == 0:
        return 0.0
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(vx * vy)


def aa_sanity(aa_pairs=None, planted_pairs=None, L_keep=contracts.L_KEEP):
    """Harness self-checks before any verdict counts (B05).

    aa_pairs: v0 vs v0. An A/A whose mixture L reaches L_keep means the arms are not exchangeable.
    planted_pairs: champion v0 vs a planted seller that can never close (the hang-up seller, R16).
      A planted arm that sells means the arms were swapped; no discordant pair at all is no signal.
    Returns {ok, reason: None|aa_imbalance|arm_swap|planted_no_signal, aa_L, planted_k, planted_m}.
    """
    res = {"ok": True, "reason": None, "aa_L": None, "planted_k": None, "planted_m": None}
    if aa_pairs:
        rows = _scored(_score(_sorted_unique([contracts.validate("Pair", p) for p in aa_pairs]), "close"))
        k = sum(1 for r in rows if r[0] > 0)
        m = sum(1 for r in rows if r[0] != 0)
        res["aa_L"] = stats.mixture_L(k, m)
        if res["aa_L"] >= L_keep:
            res.update(ok=False, reason="aa_imbalance")
            return res
    if planted_pairs is not None:
        rows = _score(_sorted_unique([contracts.validate("Pair", p) for p in planted_pairs]), "close")
        sold = sum(1 for r in rows if not r[3] and r[4]["candidate"]["sold"] == 1)
        k = sum(1 for r in _scored(rows) if r[0] > 0)
        m = sum(1 for r in _scored(rows) if r[0] != 0)
        res.update(planted_k=k, planted_m=m)
        if sold:
            res.update(ok=False, reason="arm_swap")
        elif m == 0:
            res.update(ok=False, reason="planted_no_signal")
    return res


def lock_report(pairs):
    """LOCK readout, candidate = the pick, champion = v0 (STRATEGY §4, R07).

    A pair with a failed arm is dropped (#1), so every number is over the n scored pairs.
    rate, v0_rate: close rates of the pick and of v0 as fractions; lift_pp: 100*(rate - v0_rate);
    rel: lift / v0 rate (None at a 0 rate); ci: 95% world-cluster bootstrap of lift_pp, 10,000 resamples;
    sign_p: exact two-sided sign test over worlds' mean differences (ties dropped); n: scored pairs.
    """
    for p in pairs:
        contracts.validate("Pair", p)
    pairs = _sorted_unique(pairs)
    rows = _scored(_score(pairs, "close"))
    n = len(rows)
    if n == 0:
        raise GateError("lock_report needs pairs with both arms scored")
    by_world = {}
    for d, _, _, _, p in rows:
        s, c = by_world.get(p["world_id"], (0, 0))
        by_world[p["world_id"]] = (s + d, c + 1)
    base = sum(r[4]["champion"]["sold"] for r in rows) / n
    rate = sum(r[4]["candidate"]["sold"] for r in rows) / n
    lift = 100.0 * sum(r[0] for r in rows) / n
    lo, hi = stats.cluster_bootstrap([by_world[w] for w in sorted(by_world)], LOCK_BOOT, SEED)
    up = sum(1 for s, _ in by_world.values() if s > 0)
    down = sum(1 for s, _ in by_world.values() if s < 0)
    return {"lift_pp": lift, "rate": rate, "v0_rate": base, "rel": (lift / (100.0 * base)) if base > 0 else None,
            "ci": [100.0 * lo, 100.0 * hi], "sign_p": stats.sign_test_p(up, down), "n": n}


def robust_pick(cands):
    """Final pick (STRATEGY §4, S04 §9): max of min(mean lift, worst-archetype lift) vs v0; ties go to the
    shorter prompt, then the smaller id. cands: [{id, pairs: Pair[] (candidate vs v0), words: int}].

    Pairs with a failed arm are dropped (#1); a candidate with no scored pair ranks after every other one.
    The worst archetype is taken over archetypes where some candidate has a discordant pair (#41, DELTA-SPEC
    D10 test 1): one that every candidate ties on (both arms always lose, or always sell) says nothing about
    the ranking, and at lift 0 it tied every positive champion at 0. With no such archetype, worst = mean."""
    if not cands:
        raise GateError("robust_pick needs at least one candidate")
    per = []
    for c in cands:
        ps = c.get("pairs") or []
        if not ps:
            raise GateError(f"candidate {c.get('id')!r} has no pairs")
        for p in ps:
            contracts.validate("Pair", p)
        per.append((c, _scored(_score(ps, "close"))))
    live = {r[4]["archetype"] for _, rows in per for r in rows if r[0] != 0}
    scored = []
    for c, rows in per:
        score = -math.inf
        if rows:
            arch = {}
            for d, _, _, _, p in rows:
                if p["archetype"] in live:
                    a = arch.setdefault(p["archetype"], [0, 0])
                    a[0] += d
                    a[1] += 1
            mean = sum(r[0] for r in rows) / len(rows)
            score = round(min(mean, min((s / n for s, n in arch.values()), default=mean)), 12)
        scored.append((-score, int(c.get("words", 0)), str(c["id"])))
    return min(scored)[2]
