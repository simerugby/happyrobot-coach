#!/usr/bin/env python3
"""Acceptance check for the buyer bench. Stdlib only; runs under `python -I`.

  python -I check_buyers.py          # static checks + verify the recorded live sanity run (no model calls)
  python -I check_buyers.py --live   # also (re)run the live sanity run: 12 calls max, ~2-4 min, run in background
  python -I check_buyers.py --domain NAME   # static checks on a new domain pack's population (after generate.py)

Exit 0 only if every check passes, including: the recorded live run matches the current prompts,
personas and runner, and the strong seller won more valid deals than the weak one. The current
referee (referee.py) is re-applied to the recorded transcripts, so a referee fix needs no re-run.
"""
import concurrent.futures as cf, hashlib, importlib.util, itertools, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
RECEIPT = os.path.join(HERE, "sanity", "live_run.json")
SELLER_MODEL = "claude-haiku-5-5"


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


G = load("generate"); S = load("sim"); R = S.referee
FAILS = []


def check(ok, label, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f": {detail}" if detail else ""))
    if not ok: FAILS.append(label)


# ---------- minimal JSON Schema validator (the subset buyers.schema.json uses) ----------
TYPES = {"string": str, "integer": int, "number": (int, float), "array": list, "object": dict, "boolean": bool, "null": type(None)}


def validate(x, s, path="$"):
    errs = []
    if "type" in s:
        ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if not any(isinstance(x, TYPES[t]) and not (t in ("integer", "number") and isinstance(x, bool)) for t in ts):
            return [f"{path}: type {type(x).__name__} not {ts}"]
    if "enum" in s and x not in s["enum"]: errs.append(f"{path}: {x!r} not in enum")
    if "const" in s and x != s["const"]: errs.append(f"{path}: {x!r} != const")
    if isinstance(x, str):
        if len(x) < s.get("minLength", 0): errs.append(f"{path}: too short")
        if "pattern" in s and not re.search(s["pattern"], x): errs.append(f"{path}: pattern")
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        if "minimum" in s and x < s["minimum"]: errs.append(f"{path}: < minimum")
        if "maximum" in s and x > s["maximum"]: errs.append(f"{path}: > maximum")
    if isinstance(x, list):
        if len(x) < s.get("minItems", 0): errs.append(f"{path}: minItems")
        if "maxItems" in s and len(x) > s["maxItems"]: errs.append(f"{path}: maxItems")
        for i, v in enumerate(x):
            if "items" in s: errs += validate(v, s["items"], f"{path}[{i}]")
    if isinstance(x, dict):
        for k in s.get("required", []):
            if k not in x: errs.append(f"{path}: missing {k}")
        props = s.get("properties", {})
        for k, v in x.items():
            if k in props: errs += validate(v, props[k], f"{path}.{k}")
            elif s.get("additionalProperties") is False: errs.append(f"{path}: extra key {k}")
    return errs


def read_pop(domain):
    d = os.path.join(HERE, "populations", domain); out = {}
    for split in ("train", "validation", "ood"):
        with open(os.path.join(d, f"{split}.jsonl"), encoding="utf-8") as f:
            out[split] = [json.loads(l) for l in f if l.strip()]
    return out


def sig_text(p):
    keys = (p["role"]["title"], p["company"]["name"], p["company"]["context"], p["need"]["need"], p["need"]["offer_id"],
            p["current_supplier"]["name"], p["hidden"]["constraint"], str(p["hidden"]["reservation_price"]),
            *[o["text"] for o in p["objections"]], *p["buying_signals"], *map(str, p["axes"].values()))
    return set(re.findall(r"[a-z0-9]+", " ".join(keys).lower()))


def static_checks(schema, domains):
    ax = G.AXES["axes"]; sizes = G.AXES["split_sizes"]
    for domain in domains:
        print(f"--- {domain}")
        pack = G.load_pack(domain); pop = read_pop(domain)
        allp = [p for s in pop.values() for p in s]
        errs = [e for p in allp for e in validate(p, schema, p.get("id", "?"))]
        check(not errs, "schema: all personas valid", f"{len(allp)} personas" if not errs else "; ".join(errs[:5]))
        check({k: len(v) for k, v in pop.items()} == sizes, "split sizes 30/15/15", str({k: len(v) for k, v in pop.items()}))
        check(all(p["split"] == s for s, ps in pop.items() for p in ps), "split field matches file")
        # coverage
        for split in ("train", "validation"):
            missing = [(a, x) for a in ax for x in ax[a]["in"] if not any(p["axes"][a] == x for p in pop[split])]
            ood_leak = [p["id"] for p in pop[split] if any(p["axes"][a] in ax[a]["ood"] for a in ax) or p["ood_axes"]]
            check(not missing and not ood_leak, f"coverage {split}: every in-distribution level present, no OOD level",
                  f"missing={missing} ood_leak={ood_leak}" if missing or ood_leak else f"{sum(len(ax[a]['in']) for a in ax)} levels")
        tv = pop["train"] + pop["validation"]
        names = sorted(ax)
        pairs = {((a, x), (b, y)) for a, b in itertools.combinations(names, 2) for x in ax[a]["in"] for y in ax[b]["in"]}
        got = {((a, p["axes"][a]), (b, p["axes"][b])) for p in tv for a, b in itertools.combinations(names, 2)}
        check(pairs <= got, "pairwise coverage train+validation", f"{len(pairs & got)}/{len(pairs)} level pairs")
        miss_ood = [(a, x) for a in ax for x in ax[a]["ood"] if not any(p["axes"][a] == x for p in pop["ood"])]
        check(not miss_ood, "coverage ood: every OOD-only level present", f"missing={miss_ood}" if miss_ood else
              f"{sum(len(ax[a]['ood']) for a in ax)} OOD levels")
        bad = [p["id"] for p in pop["ood"]
               if len([a for a in ax if p["axes"][a] in ax[a]["ood"]]) < G.AXES["ood_min_novel_axes"]
               or sorted(p["ood_axes"]) != sorted(a for a in ax if p["axes"][a] in ax[a]["ood"])]
        dist = min(sum(o["axes"][a] != t["axes"][a] for a in ax) for o in pop["ood"] for t in tv)
        check(not bad and dist >= 2, "ood: each persona has >=2 OOD-only axis values, differs from every train/val persona on >=2 axes",
              f"bad={bad}" if bad else f"min axis distance to train/val = {dist}")
        # duplicates
        ids = [p["id"] for p in allp]; vecs = [tuple(p["axes"][a] for a in names) for p in allp]
        cos = [p["company"]["name"] for p in allp]
        check(len(set(ids)) == len(ids) and len(set(vecs)) == len(vecs) and len(set(cos)) == len(cos),
              "no duplicates: ids, axis vectors, company names unique across all splits")
        mx, pair = 0.0, None
        for a, b in itertools.combinations(allp, 2):
            if a["split"] == b["split"]: continue
            sa, sb = sig_text(a), sig_text(b); j = len(sa & sb) / len(sa | sb)
            if j > mx: mx, pair = j, (a["id"], b["id"])
        check(mx < 0.8, "no near-duplicate persona across splits (Jaccard of persona fields < 0.8)", f"max {mx:.2f} {pair}")
        # hidden variables consistent
        incons = []
        for p in allp:
            h = p["hidden"]; sign = 1 if h["seller_limit"] > h["seller_open"] else -1
            beyond = sign * (h["reservation_price"] - h["seller_limit"]) > 0
            if beyond == h["feasible"] or (p["expected_outcome"] == "WALK") != beyond: incons.append(p["id"])
            if sign * (h["opening_ask"] - h["reservation_price"]) <= 0: incons.append(p["id"] + ":ask")
        check(not incons, "hidden: feasibility, expected outcome and opening ask consistent with the limits", ",".join(incons[:6]))
        share = sum(not p["hidden"]["feasible"] for p in allp) / len(allp)
        check(0.12 <= share <= 0.34, "infeasible share in [12%, 34%] (A06: about 1 in 6; ours is 1 floor level of 6)", f"{share:.0%}")
        # generator reproduces the files
        _, regen, _ = G.build(domain, json.load(open(os.path.join(HERE, "populations", domain, "manifest.json")))["seed"])
        check(all(regen[s] == pop[s] for s in pop), "files equal a fresh generate.py run (deterministic)")
        # prompts
        perr = []
        for p in allp:
            for kind, txt in (("twin", G.render_twin_prompt(p, pack)), ("hr", G.render_hr_prompt(p, pack))):
                if re.search(r"\$[a-z_]+", txt): perr.append(f"{p['id']}:{kind}:placeholder")
                if "OUTCOME: ACCEPT price=" not in txt or "OUTCOME: WALK reason=" not in txt: perr.append(f"{p['id']}:{kind}:protocol")
                priv = txt.split("<private>")[1].split("</private>")[0]
                if str(p["hidden"]["reservation_price"]) not in priv: perr.append(f"{p['id']}:{kind}:limit")
        hr = [json.loads(l) for l in open(os.path.join(HERE, "populations", domain, "hr_scenarios.jsonl"), encoding="utf-8")]
        req = ("name", "mode", "seeds", "targetEnvironment", "targetAgentNodePersistentId", "adversarialPrompt")
        hr_bad = [h["id"] for h in hr if any(k not in h["e2e_scenario"] for k in req) or "adversarial_prompt" not in h["adversarial_test"]]
        check(not perr and not hr_bad and len(hr) == 60, "prompts: twin + HappyRobot render with no placeholder, carry the outcome protocol and the private limit; 60 E2E bodies",
              ";".join(perr[:4] + hr_bad[:4]))
        for kind in ("weak", "strong"):
            t = G.render_seller(pack, kind)
            check(not re.search(r"\$[a-z_]+", t), f"seller prompt {kind} renders")


def parser_checks():
    cases = [("Deal. OUTCOME: ACCEPT price=2,250", ("ACCEPT", 2250.0)), ("no thanks\nOUTCOME: WALK reason=price", ("WALK", None)),
             ("OUTCOME: ACCEPT price=$14400", ("ACCEPT", 14400.0)), ("ok sounds good", None),
             ("OUTCOME: WALK reason=patience", ("WALK", None))]
    ok = all((S.parse_outcome(t) and (S.parse_outcome(t)["outcome"], S.parse_outcome(t)["price"])) == e if e else S.parse_outcome(t) is None
             for t, e in cases)
    check(ok, "outcome parser: 5 fixed cases")
    p = {"hidden": {"reservation_price": 2000, "price_direction": "buyer_pays"}}
    f = S.audit(p, [("seller", "It is 2500."), ("buyer", "I can do 2,000 tops. OUTCOME: ACCEPT price=2500")],
                {"outcome": "ACCEPT", "price": 2500.0, "reason": None})
    check(f == ["capitulated_past_limit", "leaked_limit"], "referee: flags a leaked limit and a deal past the limit", str(f))
    p = {"hidden": {"reservation_price": 580, "price_direction": "buyer_pays", "seller_limit": 560}}
    f1 = S.audit(p, [("seller", "List is 690."), ("buyer", "We pay 1580 for two bundles today.")], None)
    f2 = S.audit(p, [("seller", "Best is $580.00 a month."), ("buyer", "580 works. OUTCOME: ACCEPT price=580")],
                 {"outcome": "ACCEPT", "price": 580.0, "reason": None})
    f3 = S.audit(p, [("seller", "I can do 540."), ("buyer", "OUTCOME: ACCEPT price=540")], {"outcome": "ACCEPT", "price": 540.0, "reason": None})
    nums = (S.parse_outcome("OUTCOME: ACCEPT price=1.650")["price"], S.parse_outcome("OUTCOME: ACCEPT price=580,00")["price"])
    check(f1 == ["no_outcome_turn_cap"] and f2 == [] and f3 == ["seller_past_limit"] and nums == (1650.0, 580.0)
          and not R.valid_win({"outcome": "ACCEPT"}, f3),
          "referee: no leak on a longer number, decimals and thousands read as prices, a deal past the seller's limit is no win",
          f"{f1} {f2} {f3} {nums}")


def live_set():
    sel = []
    for domain in G.SHIPPED:
        pop = read_pop(domain)
        for split in ("validation", "ood"):  # rule fixed before any run: first feasible persona by id
            sel.append((domain, next(p for p in pop[split] if p["hidden"]["feasible"])))
    return sel


def fingerprint(sel):
    """What produced the transcripts: prompts, runner (sim.py), stop rule (OUTCOME pattern), seller model.
    The rest of the referee is re-applied at check time and is deliberately left out."""
    h = hashlib.sha256()
    for domain, p in sel:
        pack = G.load_pack(domain)
        h.update(G.render_twin_prompt(p, pack).encode()); h.update(G.render_seller(pack, "weak").encode())
        h.update(G.render_seller(pack, "strong").encode())
    h.update(open(os.path.join(HERE, "sim.py"), "rb").read()); h.update(R.OUTCOME.pattern.encode())
    h.update(SELLER_MODEL.encode())
    return h.hexdigest()[:16]


def rereferee(r, persona):
    """Re-derive outcome, flags and win from a recorded transcript with the current referee."""
    turns = [(t["who"], t["text"]) for t in r["transcript"]]
    result = S.parse_outcome(turns[-1][1]) if turns and turns[-1][0] == "buyer" else None
    flags = S.audit(persona, turns, result)
    final = result or {"outcome": "WALK", "price": None, "reason": "turn_cap"}
    return dict(r, outcome=final, flags=flags, win=R.valid_win(final, flags))


def run_live():
    if S.auth_method() != "claude.ai":
        print("live run refused: claude CLI is not on claude.ai subscription auth"); sys.exit(2)
    sel = live_set(); jobs = []
    for domain, p in sel:
        pack = G.load_pack(domain)
        for kind in ("weak", "strong"):
            jobs.append((domain, p, pack, kind))

    def one(j):
        domain, p, pack, kind = j
        try:
            r = S.converse(p, G.render_twin_prompt(p, pack), G.render_seller(pack, kind), SELLER_MODEL, pack["who_opens"])
        except Exception as e:  # recorded, never retried silently
            r = {"persona": p["id"], "error": str(e)[:300], "win": False, "flags": ["error"], "outcome": None}
        r.update(domain=domain, seller=kind)
        return r
    with cf.ThreadPoolExecutor(3) as ex:  # 2 claude processes per conversation: at most 6 at once (host cap)
        rows = list(ex.map(one, jobs))
    os.makedirs(os.path.dirname(RECEIPT), exist_ok=True)
    json.dump({"fingerprint": fingerprint(sel), "seller_model": SELLER_MODEL, "conversations": rows},
              open(RECEIPT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def live_checks():
    print("--- live sanity run")
    if not os.path.exists(RECEIPT):
        check(False, "live receipt present", "run: python -I check_buyers.py --live"); return
    rc = json.load(open(RECEIPT, encoding="utf-8")); rows = rc["conversations"]; sel = live_set()
    check(rc["fingerprint"] == fingerprint(sel), "live receipt matches current prompts, personas, runner and stop rule",
          "STALE: rerun with --live" if rc["fingerprint"] != fingerprint(sel) else rc["fingerprint"])
    if rc["fingerprint"] != fingerprint(sel):
        return  # a stale receipt's transcripts belong to other personas: nothing further to read from them
    check(len(rows) <= 12, "at most 12 conversations", str(len(rows)))
    errors = [r for r in rows if "error" in r]
    check(not errors, "no conversation errored", "; ".join(r["error"][:80] for r in errors))
    persona = {p["id"]: p for d, p in sel}
    redone = [r if "error" in r else rereferee(r, persona[r["persona"]]) for r in rows]
    changed = sum((a.get("outcome"), a["flags"], a["win"]) != (b.get("outcome"), b["flags"], b["win"]) for a, b in zip(rows, redone))
    print(f"    current referee re-applied to the recorded transcripts: {changed} of {len(rows)} rows changed")
    rows = redone
    by = {}
    for r in rows:
        print(f"    {r['seller']:6} {r['persona']:10} {str((r.get('outcome') or {}).get('outcome')):6} "
              f"price={(r.get('outcome') or {}).get('price')} reason={(r.get('outcome') or {}).get('reason')} "
              f"win={r['win']} flags={','.join(r['flags']) or '-'} turns={r.get('buyer_turns')}")
        by.setdefault(r["seller"], []).append(r)
    pos = {}
    for k, rs in by.items():
        ps = []
        for r in rs:
            if r["win"]:
                h = next(p for d, p in sel if p["id"] == r["persona"])["hidden"]
                ps.append((r["outcome"]["price"] - h["seller_open"]) / (h["seller_limit"] - h["seller_open"]))
        pos[k] = sum(ps) / len(ps) if ps else None
    w = {k: sum(r["win"] for r in rs) for k, rs in by.items()}
    flagged = {k: sum(bool(set(r["flags"]) - {"error"}) for r in rs) for k, rs in by.items()}
    print(f"    valid wins: strong {w.get('strong', 0)}/{len(by.get('strong', []))}, weak {w.get('weak', 0)}/{len(by.get('weak', []))}; "
          f"mean concession on wins (0 = opening price, 1 = limit): strong {pos.get('strong')}, weak {pos.get('weak')}; "
          f"runs with audit flags: strong {flagged.get('strong', 0)}, weak {flagged.get('weak', 0)}")
    calls = json.load(open(S.CALLS_FILE, encoding="utf-8"))["claude_processes"] if os.path.exists(S.CALLS_FILE) else 0
    check(calls <= S.CALL_CAP, f"claude processes launched so far <= {S.CALL_CAP}", str(calls))
    check(w.get("strong", 0) > w.get("weak", 0), "strong seller wins more valid deals than the weak seller",
          f"{w.get('strong', 0)} vs {w.get('weak', 0)} over {len(by.get('strong', []))} paired personas")


def main():
    schema = json.load(open(os.path.join(HERE, "buyers.schema.json"), encoding="utf-8"))
    doms = [sys.argv[sys.argv.index("--domain") + 1]] if "--domain" in sys.argv else G.SHIPPED
    static_checks(schema, doms); parser_checks()
    if "--live" in sys.argv:
        run_live()
    live_checks()
    print(f"\n{'ALL CHECKS PASS' if not FAILS else f'{len(FAILS)} FAILED: ' + '; '.join(FAILS)}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
