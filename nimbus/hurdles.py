"""Hurdle paths of lost runs (DEPTH C6): TRAIN + own TRAIN (OT) runs only.

python -I nimbus/hurdles.py <branch_dir> ...
Codes every hurdle the buyer raised, in order (fit/lines, price, detail, commitment, think-it-over, competitor,
turn length), and the hurdle open when the sale died (the last one raised before the call ended). Prints one row per
death hurdle with its full paths, distinct buyers, lost/runs, EUR at stake (lost x 12 x last quoted monthly + setup due),
whether a true answer exists, and whether a public TRAIN buyer shows it. Regex coding: spot-check before racing.
"""
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nimbus import score  # noqa: E402

H = [
    ("competitor", r"other (company|provider|operator)|another (company|provider|operator)|competitor|offered me|offer(s)? (me )?(for|at) \d|otra compañ|me ofrecen|cheaper (offer|elsewhere)"),
    ("think-it-over", r"think (about it|it over)|let me think|sleep on it|talk (to|with) my|ask my|discuss (it )?with|email me|send me|call (me )?back|pensarlo|pensármelo|consultarlo|hablarlo|mi mujer|mi marido|mi pareja"),
    ("commitment", r"commit|contract|permanen|minimum (term|period)|cancel|lock(ed)? in|penalt"),
    ("price", r"expensive|too much|over (my|our) budget|above (my|our) budget|cheaper|discount|lower (the )?price|more than (i|we) (pay|want)|can.t (pay|afford)|caro|presupuesto|descuento"),
    ("detail", r"includ|install|mesh|coverage|every room|channel|series|calls|sms|texts|upload|ping|latency|vat|tax|router|fees?\b|charges?|portab|keep (my|our) number|guarantee|final price|price rise|increase|promo"),
    ("fit/lines", r"only need|don.t need|do not need|just need|no (mobile )?lines?|one line|single line|second line|extra line|three lines|3 lines|without (the )?lines|no necesito|solo necesito|sin líneas|una línea"),
    ("turn length", r"too long|get to the point|shorter|stop talking|monologue|al grano"),
]
WINNABLE = {"fit/lines": "yes: a covering plan exists in get_catalog (surplus included)",
            "price": "partly: price_quote discount 5/10/15 or a covering cheaper plan",
            "detail": "split: fees/commitment/install/portability yes (company_docs); VAT, channels, upload, mesh coverage, call terms no source",
            "commitment": "yes: company_docs (no commitment on base plans) + discount_policy (12 months with a discount)",
            "think-it-over": "no true fact needed; public 0/20 (do not race, kill line)",
            "competitor": "no true fact needed; public 1/20 (do not race, kill line)",
            "turn length": "yes (style)", "none": "-"}
PUBLIC = {"detail": "product question 7/20", "price": "price 3/20 + setup 3/20", "fit/lines": "need mix: fiber+1 4, 3+ lines 1, no need 2 (of 20)",
          "commitment": "permanence 1/20", "competitor": "1/20", "think-it-over": "0/20", "turn length": "-", "none": "-"}


def code(text):
    hits = []
    for sent in re.split(r"(?<=[.!?])\s+", text):
        for k, rx in H:
            if re.search(rx, sent, re.I):
                hits.append(k)
                break
    return hits


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    pre = json.load(open(os.path.join(ROOT, "nimbus", "prereg.json")))
    names = {x["id"]: x["name"] for x in json.load(open(os.path.join(ROOT, "runs", "nimbus", "tests.json"), encoding="utf-8"))}
    public = set(pre["splits"]["TRAIN"])
    own = json.load(open(os.path.join(ROOT, "nimbus", "own_buyers.json"), encoding="utf-8"))
    names.update({b["id"]: b["key"] for b in own if str(b.get("key", "")).startswith("OT")})
    readable = public | {b["id"] for b in own if str(b.get("key", "")).startswith("OT")}
    F, P = score.load_fields(os.path.join(ROOT, "nimbus", "fields.json")), score.load_policy(os.path.join(ROOT, "nimbus", "policy.json"))
    rows = collections.defaultdict(lambda: {"paths": collections.Counter(), "buyers": set(), "lost": 0, "runs": 0, "eur": 0.0, "pub": False, "ids": []})
    total = lost_total = 0
    seen = set()
    for d in argv:
        sc = score.score_dir(d, F, P)
        for t, rs in sc.items():
            if t not in readable:
                continue
            for i, r in enumerate(rs, 1):
                f = os.path.join(d, f"{t}-{i}.json")
                if not os.path.exists(f):
                    continue
                run = json.load(open(f, encoding="utf-8"))
                rid = run.get("run_id") or f
                if rid in seen:
                    continue
                seen.add(rid)
                msgs = run.get("messages", [])
                seq = []
                for m in msgs[1:]:
                    if m.get("role") == "user":
                        for h in code(str(m.get("content") or "")):
                            if not seq or seq[-1] != h:
                                seq.append(h)
                death = seq[-1] if seq else "none"
                val = 0.0
                for m in msgs:
                    mm = re.search(r"final_monthly_fee['\"]?: ([\d.]+).*?setup_fee_due['\"]?: ([\d.]+)", str(m.get("content") or "")) if m.get("role") == "tool" else None
                    if mm:
                        val = 12 * float(mm.group(1)) + float(mm.group(2))
                sold = r["value_eur"] > 0
                row = rows[death]
                row["runs"] += 1
                total += 1
                if not sold:
                    lost_total += 1
                    row["lost"] += 1
                    row["eur"] += val
                    row["paths"][" > ".join(seq) or "none"] += 1
                    row["buyers"].add(names.get(t, t[:8]))
                    row["ids"].append(str(run.get("run_id", ""))[:8])
                    if t in public:
                        row["pub"] = True
    print(f"lost {lost_total} of {total} TRAIN+OT runs (dirs: {', '.join(argv)})")
    print("death hurdle | lost/runs | distinct buyers | EUR at stake | winnable | seen in public TRAIN | public-20 prevalence | top paths | run ids")
    for k, row in sorted(rows.items(), key=lambda kv: -kv[1]["eur"]):
        if not row["lost"]:
            continue
        paths = "; ".join(f"{p} ({n})" for p, n in row["paths"].most_common(3))
        print(f"{k} | {row['lost']}/{row['runs']} | {len(row['buyers'])} ({', '.join(sorted(row['buyers']))}) | {row['eur']:,.0f} | {WINNABLE[k]} | "
              f"{'yes' if row['pub'] else 'twin-only'} | {PUBLIC[k]} | {paths} | {', '.join(row['ids'][:6])}")


if __name__ == "__main__":
    main(sys.argv[1:])
