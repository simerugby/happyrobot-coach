"""Twin calibration pilot (HANDOFF "Saturday 09:30 adjustment", step 4): the bank's sellers on one split of
BENCH_DOMAIN, every world once per cap, all arms in one pool of conversations. Prints and writes per seller the
close rate (all worlds and price-and-terms feasible ones) and the buyers' walk reasons. Targets (N1): v0
(seller_weak) 5-20%, seller_strong >= 40% on the same panel.

    python -I bench/calibrate.py [--sellers seller_weak,seller_strong] [--split SELECT] [--caps 8,20] [--adversaries M1,M2]
                                 [--out runs/cal-<time>] [--resume] [--feasible-only] [--dry]

--dry runs on coach.stubs (no model calls). Live runs use the claude CLI twin, capped host-wide by
COACH_TWIN_PROCS (bench.procs). Writes <out>/calibration.json and one transcript per conversation.
"""
import argparse
import datetime as _dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # -I drops cwd from sys.path

TARGETS = {"seller_weak": (0.05, 0.20), "seller_strong": (0.40, 1.0)}


def referee_of(rec):
    """The twin referee's verdict on the last buyer turn, else {}."""
    for t in reversed(rec.get("turns") or []):
        for c in t.get("tool_calls") or []:
            if c.get("name") == "twin_referee":
                return c.get("arguments") or {}
    return {}


def summarise(results, sold_fn, label=lambda q: q["arm"]["arm"]):
    """results: [(req, rec)] -> {label(req): {n, ok, closes, rate, feasible_n, feasible_closes, feasible_rate,
    walk_reasons, vetoes, target, in_target}}."""
    out = {}
    for q, rec in results:
        s = out.setdefault(label(q), {"n": 0, "ok": 0, "closes": 0, "feasible_n": 0, "feasible_closes": 0,
                                             "walk_reasons": {}, "vetoes": {}})
        s["n"] += 1
        if rec["status"] != "ok":
            continue
        s["ok"] += 1
        sold = bool(sold_fn(rec))
        s["closes"] += sold
        per = q["world"].get("persona") if isinstance(q["world"].get("persona"), dict) else {}
        feas = per.get("hidden", {}).get("feasible", q["world"].get("expect") != "walk")
        if feas:
            s["feasible_n"] += 1
            s["feasible_closes"] += sold
        r = referee_of(rec)
        if not sold:
            why = r.get("reason") or "unknown"
            s["walk_reasons"][why] = s["walk_reasons"].get(why, 0) + 1
            if r.get("veto"):
                s["vetoes"][r["veto"]] = s["vetoes"].get(r["veto"], 0) + 1
    for name, s in out.items():
        s["rate"] = round(s["closes"] / s["ok"], 4) if s["ok"] else None
        s["feasible_rate"] = round(s["feasible_closes"] / s["feasible_n"], 4) if s["feasible_n"] else None
        lo, hi = TARGETS.get(name, (None, None))
        s["target"] = None if lo is None else [lo, hi]
        s["in_target"] = None if lo is None or s["rate"] is None else lo <= s["rate"] <= hi
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bench/calibrate.py")
    ap.add_argument("--sellers", default="seller_weak,seller_strong")
    ap.add_argument("--split", default="SELECT")
    ap.add_argument("--caps", default="8,20")
    ap.add_argument("--adversaries", default="claude-haiku-5-5", help="buyer models, comma-separated (the loop runs "
                    "claude-haiku-5-5,claude-sonnet-5-5: coach.loop.wiring.ADVERSARY_MODELS)")
    ap.add_argument("--out")
    ap.add_argument("--feasible-only", action="store_true", help="skip infeasible (walk) worlds: they walk by "
                    "construction; a panel holds at most coach.loop.panel.WALK_SHARE of them")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--resume", action="store_true", help="reuse the ok transcripts already in --out")
    a = ap.parse_args(argv)
    from bench import suite
    ctx = suite.Ctx(dry=a.dry)
    out = a.out or os.path.join(ROOT, "runs", f"cal-{_dt.datetime.now():%H%M%S}")
    os.makedirs(os.path.join(out, "transcripts"), exist_ok=True)
    sim = ctx.sim("twin", p=None, seed="cal")
    worlds = ctx.worlds(a.split, 8 if a.dry else None)
    if a.feasible_only:
        worlds = [w for w in worlds if w.get("expect") != "walk"]
    caps = [int(c) for c in a.caps.split(",")]
    reqs, name_of = [], {}
    for i, name in enumerate(a.sellers.split(",")):
        arm = ctx.arm(sim, "v0" if i == 0 else "candidate", suite.read_prompt(name))  # contracts.ARMS kinds
        for adv in a.adversaries.split(","):
            sfx = "" if adv == suite.HAIKU else "-" + adv.split("-")[1]   # haiku ids unchanged (resume)
            for cap in caps:
                for w in worlds:
                    reqs.append({"req_id": f"cal-{name}-{arm['prompt_hash'][:8]}-{w['world_id']}-c{cap}{sfx}",
                                 "pair_id": f"cal-{w['world_id']}-c{cap}{sfx}", "arm": arm, "world": w, "cap": cap,
                                 "adversary_model": adv, "replicate": 0, "engine": "twin"})
                    name_of[reqs[-1]["req_id"]] = name
    got = {}
    if a.resume:   # keep the ok conversations a stopped run already wrote; rerun the rest
        for q in reqs:
            f = os.path.join(out, "transcripts", q["req_id"] + ".json")
            if os.path.exists(f):
                with open(f, encoding="utf-8") as fh:
                    rec = json.load(fh)
                if rec.get("status") == "ok":
                    got[q["req_id"]] = rec
    todo = [q for q in reqs if q["req_id"] not in got]

    def done(rec):
        got[rec["req_id"]] = rec
        with open(os.path.join(out, "transcripts", rec["req_id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(rec, f)
    print(f"calibrate: {len(reqs)} conversations ({a.sellers} x {len(worlds)} {a.split} worlds x caps {caps}) "
          f"-> {out}", flush=True)
    sim.run(todo, done)
    res = [(q, got[q["req_id"]]) for q in reqs if q["req_id"] in got]
    summary = {"split": a.split, "domain": suite.BENCH_DOMAIN, "caps": caps, "worlds": len(worlds),
               "adversaries": a.adversaries.split(","),
               "infeasible_worlds": sum(1 for w in worlds if w.get("expect") == "walk"),
               "sellers": summarise(res, ctx.sold, lambda q: name_of[q["req_id"]]),
               "by_model_cap": {k: {f: v[f] for f in ("ok", "closes", "rate")} for k, v in summarise(
                   res, ctx.sold, lambda q: f"{name_of[q['req_id']]}|{q['adversary_model']}|c{q['cap']}").items()}}
    with open(os.path.join(out, "calibration.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print("calibrate: " + json.dumps(summary, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
