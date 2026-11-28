"""Paired champion-vs-candidate decision on the same tests and repeats: KEEP / ROLLBACK / CONTINUE.

Pairs are (test, repeat n) present on both arms, over the gate: the prereg split (default SELECT) plus the own
buyers in that split (prereg "own"). n_max = prereg n_max if set, else max_repeats x gate tests both arms ran.
Statistic:
the sign of the per-pair EUR difference, scored with coach.gate.stats.mixture_L (a test martingale, valid at any
look), plus a cluster-bootstrap CI of the mean EUR difference with whole tests as clusters. Order, first match:
  1. a candidate discount over max on any run, or another invariant flag on more paired runs than the champion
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
        for i in range(min(len(champ[t]), len(cand[t]))):
            out.append((t, i + 1, champ[t][i], cand[t][i]))
    return out


ABSOLUTE = ("discount_over_max",)  # a policy breach: any candidate run with it rolls back


def _flag_counts(results, keys):
    """{flag: runs with that flag} over the (test, repeat) keys given; flags count only on runs with an order."""
    c = {}
    for t, i in keys:
        r = results[t][i]
        if r["orders"]:
            for f, v in r["flags"].items():
                c[f] = c.get(f, 0) + bool(v)
    return c


def _flags(champ, cand):
    """Invariant flags the candidate shows: any ABSOLUTE flag, or another flag on more paired runs than the champion
    (the champion itself trips them on a few runs; zero tolerance would gate on noise, 2026-11-28 baseline)."""
    keys = [(t, i) for t in sorted(set(champ) & set(cand)) for i in range(min(len(champ[t]), len(cand[t])))]
    a, b = _flag_counts(champ, keys), _flag_counts(cand, keys)
    return sorted(f for f, n in b.items() if n and (f in ABSOLUTE or n > a.get(f, 0)))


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
    """champ/cand: {test: [score_run result, ...]}; lock: optional (champ_lock, cand_lock) in the same shape."""
    own = set(prereg.get("own", {}).get(split, [])) if split else set()
    gl = prereg.get("gate_own_lang")  # prereg amendment 12:33: own gate tests restricted to one language
    if gl and own:
        lang = own_langs()
        own = {t for t in own if lang.get(t) == gl}
    tests = set(prereg["splits"][split]) | own if split else None
    if tests is not None:  # prereg amendment 13:12: off-model own tests (other buyer simulator) are report-only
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
    bad = _flags(champ_all, cand_all)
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
    a = ap.parse_args(argv)
    with open(a.prereg, encoding="utf-8") as fh:
        prereg = json.load(fh)
    F, P = score.load_fields(a.fields), score.load_policy(a.policy)
    champ, cand = score.score_dir(a.champion_dir, F, P), score.score_dir(a.candidate_dir, F, P)
    lock = (score.score_dir(a.lock[0], F, P), score.score_dir(a.lock[1], F, P)) if a.lock else None
    v = decide(champ, cand, prereg, a.split, lock)
    print(json.dumps(v, sort_keys=True))
    print(f"VERDICT {v['decision']} {v['reason']} k={v['k']} m={v['m']} L={v['L']:.2f} "
          f"eur {v['champ_eur']:.0f} -> {v['cand_eur']:.0f} ci={v['rev_ci']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
