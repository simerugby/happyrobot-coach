"""Decide several candidates against one champion: python -I nimbus/race.py <champion_dir> <cand_dir> ... [--fields F --policy P].

For each candidate: decide.py's verdict on the gate (public SELECT + own SELECT), plus TRAIN+SELECT before/after
(valued sales / runs, EUR) over the (test, repeat) pairs both arms ran, for the CHANGELOG. Pick: the KEEP with the
highest candidate gate EUR; none if no KEEP.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nimbus import decide, score  # noqa: E402


def figures(champ, cand, tests):
    """('a/n, X EUR', 'b/n, Y EUR', regressions) over paired runs of the given tests."""
    ps = decide.pairs(champ, cand, tests)
    n = len(ps)
    sa = sum(1 for p in ps if p[2]["value_eur"] > 0)
    sb = sum(1 for p in ps if p[3]["value_eur"] > 0)
    ea = sum(p[2]["value_eur"] for p in ps)
    eb = sum(p[3]["value_eur"] for p in ps)
    by = {}
    for t, _, a, b in ps:
        by[t] = by.get(t, 0) + b["value_eur"] - a["value_eur"]
    worse = sorted(t for t, d in by.items() if d < 0)
    return f"{sa}/{n} valued sales, {ea:,.0f} EUR", f"{sb}/{n} valued sales, {eb:,.0f} EUR", worse, n


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("champion_dir")
    ap.add_argument("candidates", nargs="+")
    ap.add_argument("--prereg", default=os.path.join(ROOT, "nimbus", "prereg.json"))
    ap.add_argument("--fields", default=os.path.join(ROOT, "nimbus", "fields.json"))
    ap.add_argument("--policy", default=os.path.join(ROOT, "nimbus", "policy.json"))
    a = ap.parse_args(argv)
    with open(a.prereg, encoding="utf-8") as fh:
        pre = json.load(fh)
    names = {}
    tj = os.path.join(ROOT, "runs", "nimbus", "tests.json")
    if os.path.exists(tj):
        names = {x["id"]: x["name"] for x in json.load(open(tj, encoding="utf-8"))}
    ob = os.path.join(ROOT, "nimbus", "own_buyers.json")
    if os.path.exists(ob):
        names.update({x["id"]: x["key"] for x in json.load(open(ob, encoding="utf-8")) if x.get("id")})
    tt = os.path.join(ROOT, "runs", "nimbus", "tests-team.json")
    if os.path.exists(tt):
        names.update({x["id"]: x["name"] for x in json.load(open(tt, encoding="utf-8"))})
    F, P = score.load_fields(a.fields), score.load_policy(a.policy)
    champ = score.score_dir(a.champion_dir, F, P)
    public = set(pre["splits"]["TRAIN"]) | set(pre["splits"]["SELECT"]) | set(pre.get("own", {}).get("SELECT", []))
    pub_ids = set(pre["splits"]["TRAIN"]) | set(pre["splits"]["SELECT"])
    lang = {}
    if os.path.exists(ob):
        lang = {x["id"]: x.get("lang") for x in json.load(open(ob, encoding="utf-8")) if x.get("id")}
    own_sel = set(pre.get("own", {}).get("SELECT", []))
    off = set(pre.get("gate_exclude", []))
    own_en = {t for t in own_sel if lang.get(t) == "en"} - off
    own_es = {t for t in own_sel if lang.get(t) == "es"}
    best = None
    for c in a.candidates:
        cand = score.score_dir(c, F, P)
        v = decide.decide(champ, cand, pre)
        before, after, worse, n = figures(champ, cand, public)
        worse = [names.get(t, t[:8]) for t in worse]
        print(f"{c}: VERDICT {v['decision']} {v['reason']} k={v['k']} m={v['m']} L={v['L']:.2f} "
              f"gate eur {v['champ_eur']:.0f} -> {v['cand_eur']:.0f} ci={[round(x) if x is not None else None for x in v['rev_ci']]}")
        print(f"   TRAIN+SELECT {before} -> {after} over {n} paired runs; worse: {', '.join(worse) or 'none'}")
        # report-only splits (prereg amendment 12:30): the hidden set is built like the public 20 (all English)
        for label, ids in (("public TRAIN+SELECT", pub_ids), ("own SELECT English", own_en), ("own SELECT Spanish", own_es), ("own SELECT off-model", own_sel & off)):
            b, a_, _, k = figures(champ, cand, ids)
            print(f"   {label}: {b} -> {a_} over {k} paired runs")
        if v["decision"] == "KEEP" and (best is None or v["cand_eur"] > best[1]):
            best = (c, v["cand_eur"])
    print(f"PICK {best[0] if best else 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
