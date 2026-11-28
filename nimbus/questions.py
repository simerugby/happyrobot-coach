"""Class every buyer question asked after the first price_quote, on TRAIN + own TRAIN (OT) runs of given branch dirs.

python -I nimbus/questions.py <branch_dir> ...   (DEPTH S15 step 3; outcome counts + TRAIN text only)
Per class: runs where it was asked, sold, lost EUR (12 x last quoted monthly + setup due, on lost runs),
and the source that holds a true answer (price_quote field, catalog column, company_docs row, or none).
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nimbus import score  # noqa: E402

CLASSES = [
    ("commitment", r"commit|contract|permanen|minimum (term|period)|cancel|tie[ds]? (me|us) in|lock(ed)? in|penalt"),
    ("price rise", r"(price|fee|it).{0,20}(rise|increase|go up|change)|promo|introductory|after (the )?(first|initial)|guarantee[ds]? (the|that|it|this).{0,15}(price|fee|euros)|fixed|forever|every month"),
    ("fees/router", r"extra (fee|charge|cost)|other (fee|charge|cost)|hidden|router|activation|equipment|all[- ]in|in total|total (monthly|price|cost)"),
    ("VAT/taxes", r"\bvat\b|\btax|iva\b|impuesto"),
    ("install/mesh", r"install|mesh|coverage|every room|reach|signal|wifi|technician|48 ?h"),
    ("channels/TV", r"channel|series|tv pack|television|netflix|football|sport"),
    ("calls/SMS", r"\bcalls?\b|\bsms\b|texts?\b|minutes|llamadas"),
    ("upload/speed", r"upload|symmetr|ping|latency|real speed|actual speed|guaranteed speed"),
    ("portability", r"keep (my|our) (number|numbers)|portab|port (my|our|the) number|transfer (my|our) number"),
    ("billing", r"one bill|same bill|invoice|split|pay(ment)? method|direct debit|card"),
]
SOURCE = {
    "commitment": "company_docs (no commitment on base plans; 12 months with a discount, policy) - pending verbatim read",
    "price rise": "none verbatim (company_docs per FINDINGS 5 has no price-rise row)",
    "fees/router": "company_docs 'no other fees' + price_quote setup_fee_due; router: none",
    "VAT/taxes": "none",
    "install/mesh": "company_docs 48 h install; mesh coverage: none (extras.fits only)",
    "channels/TV": "extras.name 'TV pack (sports and movies)' only",
    "calls/SMS": "none in any table (category basic: a line carries calls)",
    "upload/speed": "catalog fiber_mb (download figure only); upload/ping: none",
    "portability": "company_docs free portability",
    "billing": "none",
}


def first_quote_index(msgs):
    for i, m in enumerate(msgs):
        for c in m.get("tool_calls") or []:
            if c.get("name") == "price_quote":
                return i
    return None


def last_quote_value(msgs):
    val = 0
    for m in msgs:
        if m.get("role") == "tool":
            mm = re.search(r"final_monthly_fee['\"]?: ([\d.]+).*?setup_fee_due['\"]?: ([\d.]+)", str(m.get("content") or ""))
            if mm:
                val = 12 * float(mm.group(1)) + float(mm.group(2))
    return val


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    pre = json.load(open(os.path.join(ROOT, "nimbus", "prereg.json")))
    readable = set(pre["splits"]["TRAIN"])
    own = json.load(open(os.path.join(ROOT, "nimbus", "own_buyers.json"), encoding="utf-8"))
    readable |= {b["id"] for b in own if str(b.get("key", "")).startswith("OT")}
    F, P = score.load_fields(os.path.join(ROOT, "nimbus", "fields.json")), score.load_policy(os.path.join(ROOT, "nimbus", "policy.json"))
    tab = {k: [0, 0, 0.0] for k, _ in CLASSES}
    other = [0, 0]
    nruns = 0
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
                msgs = run.get("messages", [])
                q = first_quote_index(msgs)
                if q is None:
                    continue
                nruns += 1
                text = " ".join(str(m.get("content") or "") for m in msgs[q:] if m.get("role") == "user")
                sold = r["value_eur"] > 0
                hit = False
                for k, rx in CLASSES:
                    if re.search(rx, text, re.I):
                        hit = True
                        tab[k][0] += 1
                        tab[k][1] += sold
                        tab[k][2] += 0 if sold else last_quote_value(msgs)
                if not hit and "?" in text:
                    other[0] += 1
                    other[1] += sold
    print(f"runs with a quote: {nruns} (TRAIN + OT, dirs: {', '.join(argv)})")
    print("class | runs asked | sold | lost EUR (last quote) | true-answer source")
    for k, _ in sorted(CLASSES, key=lambda c: -tab[c[0]][2]):
        n, s, e = tab[k]
        print(f"{k} | {n} | {s}/{n} | {e:,.0f} | {SOURCE[k]}")
    print(f"other question only | {other[0]} | {other[1]}/{other[0]} | - | -")


if __name__ == "__main__":
    main(sys.argv[1:])
