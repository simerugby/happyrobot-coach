"""Our 4 measurement checks on own-buyer runs (the organizers keep Northstars locked, so the coach grades these itself).

python -I nimbus/own_checks.py runs/nimbus/<branch> [--buyers nimbus/own_buyers.json --policy nimbus/policy.json --fields nimbus/fields.json]

Per run, from the create_order arguments and the catalog (no transcript reading, no LLM):
  needs   the ordered plan + extras cover the buyer's stated fiber speed, lines, GB per line, whole-home WiFi, TV
  budget  the ordered monthly fee is at or below the buyer's stated budget
  quote   the order's monthly fee equals the last price_quote (score.py's price_mismatch flag, inverted)
  one     at most one create_order
needs/budget/quote are n/a on a run with no order. `own_eur` = score.py's value, zeroed when needs or budget fail
(the organizers' rule: an uncovered need or an over-budget order is worth 0).
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nimbus import score  # noqa: E402

LINE_EXTRAS = {"LINE_30": 30, "LINE_UNL": 999}


def _ids(v):
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v).replace(";", ",").split(",") if x.strip()]


def covers(need, plan_id, extras, catalog):
    p = catalog.get(plan_id)
    if not p:
        return None
    gbs = [p["gb_per_line"]] * p["lines"] + [LINE_EXTRAS[e] for e in extras if e in LINE_EXTRAS]
    ok_lines = len([g for g in gbs if g >= need["gb"]]) >= need["lines"]
    return (p["fiber_mb"] >= need["fiber_mb"] and ok_lines
            and (not need["mesh"] or "MESH" in extras) and (not need["tv"] or "TV_PACK" in extras))


def check_run(run, need, F, P):
    r = score.score_run(run, F, P)
    calls = score.tool_calls(run, F)
    orders = [c for c in calls if c[1] == F["order_tool"]]
    out = {"sold": r["sold"], "eur": r["value_eur"], "orders": r["orders"], "one": r["orders"] <= 1,
           "needs": None, "budget": None, "quote": None}
    if orders:
        args = orders[-1][2] or {}
        res = orders[-1][3] or {}
        plan = args.get("plan_id") or res.get("plan_id")
        extras = _ids(args.get("extra_ids", res.get("extra_ids")))
        out["needs"] = covers(need, plan, extras, P.get("catalog", {}))
        out["budget"] = None if r["monthly"] is None else r["monthly"] <= need["budget"] + 1e-9
        out["quote"] = not r["flags"]["price_mismatch"]
    out["own_eur"] = 0.0 if (out["needs"] is False or out["budget"] is False) else r["value_eur"]
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("branch_dir")
    ap.add_argument("--buyers", default=os.path.join(ROOT, "nimbus", "own_buyers.json"))
    ap.add_argument("--policy", default=os.path.join(ROOT, "nimbus", "policy.json"))
    ap.add_argument("--fields", default=os.path.join(ROOT, "nimbus", "fields.json"))
    a = ap.parse_args(argv)
    buyers = json.load(open(a.buyers, encoding="utf-8"))
    F, P = score.load_fields(a.fields), score.load_policy(a.policy)
    tot = {"runs": 0, "orders": 0, "sold": 0, "needs": 0, "budget": 0, "quote": 0, "one": 0, "eur": 0.0, "own_eur": 0.0}
    for test, runs in score.load_runs(a.branch_dir).items():
        if test not in buyers:
            continue
        for i, run in enumerate(runs, 1):
            o = check_run(run, buyers[test], F, P)
            tot["runs"] += 1
            tot["orders"] += o["orders"] > 0
            tot["sold"] += bool(o["sold"])
            for k in ("needs", "budget", "quote", "one"):
                tot[k] += o[k] is True
            tot["eur"] += o["eur"]
            tot["own_eur"] += o["own_eur"]
            f = lambda v: "n/a" if v is None else ("ok" if v else "FAIL")  # noqa: E731
            print(f"{buyers[test]['name']}-{i}\tsold={o['sold']}\torders={o['orders']}\tneeds={f(o['needs'])}"
                  f"\tbudget={f(o['budget'])}\tquote={f(o['quote'])}\tone={f(o['one'])}\teur={o['eur']:.0f}\town_eur={o['own_eur']:.0f}")
    t = tot
    print(f"total: runs={t['runs']} with_order={t['orders']} sold={t['sold']} needs_ok={t['needs']}/{t['orders']} "
          f"budget_ok={t['budget']}/{t['orders']} quote_ok={t['quote']}/{t['orders']} one_ok={t['one']}/{t['runs']} "
          f"eur={t['eur']:.0f} own_eur={t['own_eur']:.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
