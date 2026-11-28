"""Paired champion-vs-candidate decision on the same tests and repeats: KEEP / ROLLBACK / CONTINUE.

Pairs are (test, repeat n) present on both arms, over the gate: the prereg split (default SELECT) plus the own
buyers in that split (prereg "own"). n_max = prereg n_max if set, else max_repeats x gate tests both arms ran.
Statistic:
the sign of the per-pair EUR difference, scored with coach.gate.stats.mixture_L (a test martingale, valid at any
look), plus a cluster-bootstrap CI of the mean EUR difference with whole tests as clusters. Order, first match:
  1. a candidate discount over max on any run, or another invariant flag exceeding the champion's paired count
     by at least relative_flag_margin (default 3)
     (all splits given)                                                -> ROLLBACK invariant:<flag>
  2. LOCK given and candidate LOCK EUR < champion LOCK EUR             -> ROLLBACK lock_regression
  3. a candidate run failure (sold=None) the champion did not have    -> CONTINUE run_fail (re-run it)
  4. L >= L_keep and the candidate loses more discordant pairs         -> ROLLBACK harm
  5. L >= L_keep and wins more: CI low >= 0 -> KEEP, else CONTINUE revenue_ci
  6. pairs >= n_max: one-sided L_up >= L_keep and CI low >= 0 -> KEEP, else ROLLBACK inconclusive
  7. otherwise                                                         -> CONTINUE
ROLLBACK means: leave the branch, nothing live changed. L_keep and n_max come from prereg.json.
LOCK is not part of a per-change decision: it runs at ~15:00 with champion = v1 and candidate = the current
champion, where only rows 1 and 2 matter (ROLLBACK there = redeploy the previous champion).
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # -I drops the script dir and cwd

from coach import contracts  # noqa: E402
from coach.gate import stats  # noqa: E402
from nimbus import score  # noqa: E402

SEED = 20261128
BOOT = 2000


def pairs(champ, cand, tests=None):
    """[(test, n, champ_result, cand_result)] over repeats both arms ran."""
    out = []
    for t in sorted(set(champ) & set(cand)):
        if tests is not None and t not in tests:
            continue
        a = {r["repeat"]: r for r in champ[t]}
        b = {r["repeat"]: r for r in cand[t]}
        for n in sorted(a.keys() & b.keys()):
            out.append((t, n, a[n], b[n]))
    return out


ABSOLUTE = ("discount_over_max",)  # a policy breach: any candidate run with it rolls back


def _flag_counts(results):
    c = {}
    for r in results:
        if r["orders"]:
            for f, v in r["flags"].items():
                c[f] = c.get(f, 0) + bool(v)
    return c


def _flags(champ, cand, margin, margin_pct=0):
    """margin_pct (prereg relative_flag_margin_pct, D4 Simeón 13:5x): the margin is max(margin, ceil(pct% of paired runs
    where either arm ordered)), so it scales with race size (full-size A/A: margin 3 false ROLLBACK 10.5%, scaled 0.0%)."""
    ps = pairs(champ, cand)
    a, b = _flag_counts(p[2] for p in ps), _flag_counts(p[3] for p in ps)
    n_order = sum(1 for p in ps if p[2]["orders"] or p[3]["orders"])
    margin = max(margin, -(-margin_pct * n_order // 100))
    absolute = {f for runs in cand.values() for r in runs if r["orders"] for f in ABSOLUTE if r["flags"].get(f)}
    relative = {f for f, n in b.items() if f not in ABSOLUTE and n and n - a.get(f, 0) >= margin}
    return sorted(absolute | relative)


def _eur(rs):
    return sum(r["value_eur"] for r in rs)


def own_langs(path=None):
    """{test_id: 'en' | 'es'} for own buyers (nimbus/own_buyers.json)."""
    path = path or os.path.join(ROOT, "nimbus", "own_buyers.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return {x["id"]: x.get("lang") for x in json.load(fh) if x.get("id")}


def decide(champ, cand, prereg, split="SELECT", lock=None):
    """champ/cand: {test: [score_dir result with repeat, ...]}; lock: optional arms in the same shape."""
    own = set(prereg.get("own", {}).get(split, [])) if split else set()
    gl = prereg.get("gate_own_lang")  # prereg amendment 12:33: own gate tests restricted to one language
    if gl and own:
        lang = own_langs()
        own = {t for t in own if lang.get(t) == gl}
    tests = set(prereg["splits"][split]) | own if split else None
    if tests is not None:  # prereg amendment 12:45: off-model own tests (other buyer simulator) are report-only
        tests -= set(prereg.get("gate_exclude", []))
    L_keep = prereg.get("L_keep", contracts.L_KEEP)
    ps = pairs(champ, cand, tests)
    n_max = prereg.get("n_max") or prereg.get("max_repeats", 6) * max(1, len({p[0] for p in ps}))
    scored = [p for p in ps if p[2]["sold"] is not None and p[3]["sold"] is not None]
    k = sum(1 for p in scored if p[3]["value_eur"] > p[2]["value_eur"])
    m = sum(1 for p in scored if p[3]["value_eur"] != p[2]["value_eur"])
    by_test = {}
    for t, _, a, b in scored:
        s, n = by_test.get(t, (0.0, 0))
        by_test[t] = (s + b["value_eur"] - a["value_eur"], n + 1)
    lo, hi = stats.cluster_bootstrap([by_test[t] for t in sorted(by_test)], BOOT, SEED)
    per_test = {t: (1 if s > 0 else -1 if s < 0 else 0) for t, (s, n) in by_test.items()}
    L = stats.mixture_L(k, m)
    v = {"pairs": len(ps), "scored": len(scored), "k": k, "m": m, "L": L, "L_keep": L_keep, "n_max": n_max,
         "rev_ci": [lo, hi], "per_test_sign": per_test, "champ_eur": sum(p[2]["value_eur"] for p in scored),
         "cand_eur": sum(p[3]["value_eur"] for p in scored)}

    def out(decision, reason):
        v.update(decision=decision, reason=reason)
        return v

    champ_all, cand_all = dict(champ), dict(cand)
    if lock:
        champ_all.update({"LOCK:" + t: rs for t, rs in lock[0].items()})
        cand_all.update({"LOCK:" + t: rs for t, rs in lock[1].items()})
    bad = _flags(champ_all, cand_all, prereg.get("relative_flag_margin", 3), prereg.get("relative_flag_margin_pct", 0))
    if bad:
        return out("ROLLBACK", "invariant:" + bad[0])
    if lock:
        cl, xl = sum(_eur(r) for r in lock[0].values()), sum(_eur(r) for r in lock[1].values())
        v["lock_eur"] = [cl, xl]
        if xl < cl:
            return out("ROLLBACK", "lock_regression")
    if any(p[3]["sold"] is None and p[2]["sold"] is not None for p in ps):
        return out("CONTINUE", "run_fail")
    if L >= L_keep and k < m - k:
        return out("ROLLBACK", "harm")
    if L >= L_keep and k > m - k:
        return out("KEEP", "evidence") if lo is not None and lo >= 0 else out("CONTINUE", "revenue_ci")
    if len(ps) >= n_max:
        if k > m - k and stats.mixture_L_up(k, m) >= L_keep and lo is not None and lo >= 0:
            return out("KEEP", "evidence_at_n_max")
        return out("ROLLBACK", "inconclusive")
    return out("CONTINUE", "need_pairs")


def stage2(champ, cand, prereg, split="SELECT", n_perm=20000):
    """Stage-2 check on FRESH concurrent runs (prereg proposed_amendment part 2, active only on Simeón's yes):
    one-sided sign-flip permutation test by whole test on the summed EUR difference over the gate pairs, plus the
    decide() verdict on the same runs, which must not be a ROLLBACK. KEEP when p < 0.05 and no ROLLBACK."""
    import random
    v = decide(champ, cand, prereg, split)
    gate = set(v["per_test_sign"])
    diffs = []
    for t in sorted(gate):
        ps = [p for p in pairs(champ, cand, {t}) if p[2]["sold"] is not None and p[3]["sold"] is not None]
        if ps:
            diffs.append(sum(p[3]["value_eur"] - p[2]["value_eur"] for p in ps))
    obs = sum(diffs)
    rng = random.Random(SEED)
    hits = sum(1 for _ in range(n_perm) if sum(x if rng.random() < 0.5 else -x for x in diffs) >= obs) if diffs else n_perm
    p = (hits + 1) / (n_perm + 1)
    keep = p < 0.05 and obs > 0 and v["decision"] != "ROLLBACK"
    return {"stage2_p": p, "stage2_obs_eur": obs, "stage2_tests": len(diffs), "decide": v["decision"],
            "decide_reason": v["reason"], "stage2": "KEEP" if keep else "NO_KEEP"}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("champion_dir")
    ap.add_argument("candidate_dir")
    ap.add_argument("--prereg", default=os.path.join(ROOT, "nimbus", "prereg.json"))
    ap.add_argument("--split", default="SELECT")
    ap.add_argument("--lock", nargs=2, metavar=("CHAMP_LOCK_DIR", "CAND_LOCK_DIR"))
    ap.add_argument("--fields")
    ap.add_argument("--policy")
    ap.add_argument("--stage2", action="store_true", help="stage-2 permutation check on fresh concurrent runs")
    a = ap.parse_args(argv)
    with open(a.prereg, encoding="utf-8") as fh:
        prereg = json.load(fh)
    F, P = score.load_fields(a.fields), score.load_policy(a.policy)
    champ, cand = score.score_dir(a.champion_dir, F, P), score.score_dir(a.candidate_dir, F, P)
    if a.stage2:
        s = stage2(champ, cand, prereg, a.split)
        print(json.dumps(s, sort_keys=True))
        print(f"STAGE2 {s['stage2']} p={s['stage2_p']:.4f} eur_diff={s['stage2_obs_eur']:+.0f} over {s['stage2_tests']} tests; "
              f"decide {s['decide']} {s['decide_reason']}")
        return 0
    lock = (score.score_dir(a.lock[0], F, P), score.score_dir(a.lock[1], F, P)) if a.lock else None
    v = decide(champ, cand, prereg, a.split, lock)
    print(json.dumps(v, sort_keys=True))
    print(f"VERDICT {v['decision']} {v['reason']} k={v['k']} m={v['m']} L={v['L']:.2f} "
          f"eur {v['champ_eur']:.0f} -> {v['cand_eur']:.0f} ci={v['rev_ci']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
