"""D3 tier 2 (prereg d3_hybrid, adopted 14:27): P(true gain > 0) per fork under the skeptical empirical prior.

python -I nimbus/posterior.py <arm_dir> <fork_dir> [<fork_dir> ...]
Prior: normal, mean -20, SD 37 EUR per run (37 past candidates, BOTTLENECKS-AND-ROI.md section 7).
Likelihood: the mean EUR difference per scored gate pair (decide.py), with SE from decide.py's 95% cluster-bootstrap CI
by test (SE = (hi - lo) / 3.92). Posterior normal-normal; prints P, the checks tier 2 needs, and the tier-2 verdict.
"""
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nimbus import decide, race, score  # noqa: E402

PRIOR_MEAN, PRIOR_SD, P_MIN = -20.0, 37.0, 0.80


def posterior(v):
    n = v["scored"] or 1
    d = (v["cand_eur"] - v["champ_eur"]) / n
    lo, hi = v["rev_ci"]
    se = max((hi - lo) / 3.92, 1e-6) if lo is not None and hi is not None else 1e6
    pv = 1 / (1 / PRIOR_SD ** 2 + 1 / se ** 2)
    pm = pv * (PRIOR_MEAN / PRIOR_SD ** 2 + d / se ** 2)
    return d, se, pm, math.sqrt(pv), 0.5 * (1 + math.erf(pm / math.sqrt(2 * pv)))


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    arm, forks = argv[0], argv[1:]
    pre = json.load(open(os.path.join(ROOT, "nimbus", "prereg.json"), encoding="utf-8"))
    F = score.load_fields(os.path.join(ROOT, "nimbus", "fields.json"))
    P = score.load_policy(os.path.join(ROOT, "nimbus", "policy.json"))
    champ = score.score_dir(arm, F, P)
    lang = decide.own_langs()
    pub = set(pre["splits"]["SELECT"])
    own_en = {t for t in pre["own"]["SELECT"] if lang.get(t) == "en"} - set(pre.get("gate_exclude", []))
    for f in forks:
        cand = score.score_dir(f, F, P)
        v = decide.decide(champ, cand, pre)
        d, se, pm, ps, p = posterior(v)
        over = sum(1 for rs in cand.values() for r in rs if r["orders"] and r["flags"].get("discount_over_max"))
        pb = race.figures(champ, cand, pub)
        oe = race.figures(champ, cand, own_en)
        pub_ok = sum(x[3]["value_eur"] - x[2]["value_eur"] for x in decide.pairs(champ, cand, pub)) >= 0
        own_ok = sum(x[3]["value_eur"] - x[2]["value_eur"] for x in decide.pairs(champ, cand, own_en)) >= 0
        ok = p >= P_MIN and v["decision"] != "ROLLBACK" and over == 0 and pub_ok and own_ok
        print(f"{os.path.basename(f)}: mean diff {d:+.1f} EUR/pair (SE {se:.1f}, {v['scored']} pairs); posterior mean {pm:+.1f} "
              f"SD {ps:.1f}; P(gain>0) = {p:.3f}; decide {v['decision']} {v['reason']}; over-cap {over}; "
              f"public {pb[0]} -> {pb[1]}; own EN {oe[0]} -> {oe[1]}; TIER2 {'SHIP-ELIGIBLE' if ok else 'NO'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
