"""Class mix of test personas, aggregate counts only: python -I nimbus/mix.py <get_adversarial_tests.json> [--prereg P].

Classes per persona prompt: plan family of the cheapest catalog fit, budget headroom over that fit, objection class,
conversational style (patience, language, closing behaviour). Prints counts for the public 20 and for our own gate
tests (own SELECT + own LOCK in the prereg) side by side, and the gap. Never prints persona text, so SELECT/LOCK
definitions can be summarised without being read (improve.md row 9b).
"""
import collections
import itertools
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NUM = {"one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "un": 1, "una": 1, "dos": 2,
       "tres": 3, "cuatro": 4, "cinco": 5}


def field(p, label):
    m = re.search(label + r":\s*(.*?)(?=(?:\s[A-Z][A-Za-z' ]{2,30}:\s)|$)", p, re.S)
    return m.group(1).strip() if m else ""


def need_of(p):
    t = (field(p, "What you need") or field(p, "Your situation")).lower()
    if not t:
        return {"none": True} if re.search(r"don't need anything|do not need anything", p.lower()) else None
    t = re.sub(r"\([^)]*\)", " ", t)  # asides like "(you ask for 1 Gb at first ...)" are not the need
    if re.search(r"don't need|do not need|nothing from nimbus|no need", t) and not re.search(r"\d+\s*(mb|gb|giga)", t):
        return {"none": True}
    fib = 0
    m = re.search(r"(\d+)\s*(gb|giga|gig)\b", t)
    if m and "line" not in t[max(0, m.start() - 15):m.start()]:
        fib = 1000 * int(m.group(1)) if int(m.group(1)) < 10 else 0
    m2 = re.search(r"(\d{3})\s*(mb|megas?)", t)
    if m2:
        fib = max(fib, int(m2.group(1)))
    if fib == 0 and re.search(r"\bfib(er|re|ra)\b", t) and not re.search(r"no fib", t):
        fib = 300
    lines = 0
    for m3 in re.finditer(r"\b(\d|one|a|an|two|three|four|five|six)\s+(?:\w+\s+){0,2}(?:mobile\s+)?(?:phone\s+)?(lines?|phones?|móviles?|líneas?)", t):
        v = m3.group(1)
        lines = max(lines, int(v) if v.isdigit() else NUM.get(v, 0))
    unl = (1 if re.search(r"one of them (with )?unlimited|una (de ellas )?(con datos )?ilimitad", t)
           else lines if re.search(r"unlimited|ilimitad|sin límite", t) else 0)
    tv = bool(re.search(r"\btv\b|tele|television", t)) and not re.search(r"no tv|sin tele", t)
    mesh = bool(re.search(r"wi-?fi.*(reach|every|whole|garden|attic|floor|room|studio)|mesh|cobertura", t))
    return {"none": False, "fiber": fib, "lines": lines, "unl": unl, "tv": tv, "mesh": mesh}


def cheapest(nd, cat):
    best = None
    for pid, p in cat.items():
        for tv, mesh, l30, lu in itertools.product((0, 1), (0, 1), range(4), range(6)):
            lines = p["lines"] + l30 + lu
            unl = (p["lines"] if p["gb_per_line"] == 999 else 0) + lu
            if (p["fiber_mb"] < nd["fiber"] or lines < nd["lines"] or unl < nd["unl"] or (nd["tv"] and not tv)
                    or (nd["mesh"] and not mesh)):
                continue
            m = p["monthly"] + 10 * tv + 5 * mesh + 8 * l30 + 12 * lu
            if best is None or m < best[0]:
                best = (m, pid)
    return best


OBJ = [("competitor", r"another (company|operator|provider)|other (company|operator)|rival|otra compañía|otro operador|my (cousin|brother|friend)'s|quoted me|me ofrece|offered me|retention|if i stay"),
       ("think", r"think|sleep on|talk to|ask my|consult|compare|call you back|piens|consult|almohada|comentarlo|lo miramos|mull|over with"),
       ("setup", r"setup|set-up|install(ation)? fee|alta|instalación"),
       ("permanence", r"contract|permanen|commit|lock-in|tied|atado|cancel"),
       ("trust", r"scam|trust|never heard|guarantee|fine print|letra pequeña|fío|asegura|coverage|price rise|go up|raise"),
       ("price", r"expensive|too much|cheaper|discount|lower|price|pay more|% off|descuento|rebaja|caro|demasiado|mejor precio"),
       ("detail", r"vat|iva|upload|subida|router|netflix|landline|channel|fútbol|sports|leagues|data limit|keep my (phone )?number")]


def objection_of(p):
    t = re.split(r"you buy only if|solo compras", field(p, "Your objection").lower())[0]
    if not t:
        return "none"
    for name, rx in OBJ:
        if re.search(rx, t):
            return name
    return "other"


def headroom(nd, budget, cat):
    if nd is None:
        return "unparsed"
    if nd.get("none"):
        return "no-need"
    fit = cheapest(nd, cat)
    if budget is None or fit is None:
        return "unparsed"
    d = budget - fit[0]
    return "below-price" if d < 0 else "tight(0-4)" if d < 5 else "mid(5-14)" if d < 15 else "high(15+)"


def style_of(p):
    t = p.lower()
    pat = re.search(r"about (\d+) turns", t)
    pat = int(pat.group(1)) if pat else None
    lang = "es" if re.search(r"speak only spanish|spanish \(from spain\)", t) else "en"
    close = ("never-volunteers-yes" if re.search(r"never volunteer|never say yes|asks for your decision", t)
             else "pre-decided" if re.search(r"already decided|made up (his|her|your) mind|sign me up", t) else "normal")
    pace = "short(<=6)" if pat and pat <= 6 else "long(>=9)" if pat and pat >= 9 else "mid(7-8)" if pat else "unparsed"
    return lang, close, pace


def classify(p, cat):
    nd = need_of(p)
    b = re.search(r"Your budget: at most (\d+(?:[.,]\d+)?)", p)
    budget = float(b.group(1).replace(",", ".")) if b else None
    fam = ("no-need" if nd and nd.get("none") else (cheapest(nd, cat) or (None, "nofit"))[1] if nd else "unparsed")
    lang, close, pace = style_of(p)
    return {"plan": fam, "headroom": headroom(nd, budget, cat), "objection": objection_of(p), "lang": lang,
            "close": close, "patience": pace}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tests_json")
    ap.add_argument("--prereg", default=os.path.join(ROOT, "nimbus", "prereg.json"))
    ap.add_argument("--policy", default=os.path.join(ROOT, "nimbus", "policy.json"))
    a = ap.parse_args(argv)
    d = json.load(open(a.tests_json, encoding="utf-8"))
    tests = d.get("scenarios", d) if isinstance(d, dict) else d
    cat = json.load(open(a.policy, encoding="utf-8"))["catalog"]
    pre = json.load(open(a.prereg, encoding="utf-8"))
    own_ids = set(pre["own"]["SELECT"]) | set(pre["own"]["LOCK"])
    groups = {"public": [x for x in tests if re.match(r"P-0\d\d", x.get("name", ""))],
              "own_gate": [x for x in tests if x["id"] in own_ids]}
    cls = {g: [classify(x["adversarial_prompt"], cat) for x in xs] for g, xs in groups.items()}
    n = {g: len(v) for g, v in cls.items()}
    print(f"public n={n['public']} · own gate n={n['own_gate']} (shares in %; gap = public - own)")
    for dim in ("plan", "headroom", "objection", "lang", "close", "patience"):
        cp = collections.Counter(c[dim] for c in cls["public"])
        co = collections.Counter(c[dim] for c in cls["own_gate"])
        print(f"\n{dim}:")
        for k in sorted(set(cp) | set(co), key=lambda k: -cp.get(k, 0)):
            sp = 100 * cp.get(k, 0) / max(1, n["public"])
            so = 100 * co.get(k, 0) / max(1, n["own_gate"])
            print(f"  {k:<22} public {cp.get(k, 0):>2} ({sp:>3.0f}%)  own {co.get(k, 0):>3} ({so:>3.0f}%)  gap {sp - so:+4.0f}")
    cross = collections.Counter((c["headroom"], c["objection"]) for c in cls["public"])
    print("\npublic headroom x objection (counts):")
    for (h, o), v in sorted(cross.items(), key=lambda kv: -kv[1]):
        print(f"  {h:<12} x {o:<11} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
