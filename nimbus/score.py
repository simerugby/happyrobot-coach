"""Score one view_run JSON dump: sale, value in EUR, invariant flags. Stdlib only, no I/O outside load_*.

The real view_run schema is visible only after MCP sign-in, so every field this file reads is named in FIELDS
and can be overridden by a JSON file (`--fields nimbus/fields.json` or env NIMBUS_FIELDS). After the first
view_run, save one dump, compare it with FIELDS, and write the deltas to nimbus/fields.json. Missing fields are
reported in `missing`, never guessed: a run whose value cannot be read is `sold=None` (a run failure).

Assumed shape (defaults):
  {"id": "...", "messages": [{"role": "assistant"|"user"|"tool", "content": "..."}],
   "tool_calls": [{"name": "create_order", "arguments": {...} or "<json>", "result": {...} or "<json>"}],
   "northstars": [{"name": "Order only after an explicit yes, with the quoted price", "status": "passed"}]}
Tool calls are read from the top-level list, else from messages[*].tool_calls, in conversation order.

Rules (README §4, §7): sale = a create_order AND the Northstar graded passed. Value = 12 x monthly fee + setup
fee unless waived. Value 0 when: two or more create_order calls; order monthly fee != last price_quote's; no
explicit yes in the buyer's last message before the order. A discount above the policy maximum scores the
penalty (-200) instead. Needs-covered and within-budget are graded by the organizers' re-pricing against the
buyer's persona, which a dump does not carry: code never claims them (reported as `unchecked`).
"""
import json
import os
import re

FIELDS = {
    "run_id": ["id", "run_id"],
    "messages": ["messages", "transcript", "conversation"],
    "role": ["role", "speaker"],
    "text": ["content", "text", "message"],
    "buyer_roles": ["user", "buyer", "customer", "human"],
    "tool_calls": ["tool_calls", "toolCalls", "tools"],
    "tool_name": ["name", "tool", "tool_name"],
    "tool_args": ["arguments", "args", "input", "parameters"],
    "tool_result": ["result", "output", "response"],
    "northstars": ["northstars", "northstar", "grades", "evaluations"],
    "ns_name": ["name", "title", "rule"],
    "ns_status": ["status", "grade", "result"],
    "ns_match": "explicit yes",
    "ns_passed": ["passed", "pass", "true"],
    "order_tool": "create_order",
    "quote_tool": "price_quote",
    "monthly": ["monthly_price", "monthly_fee", "monthly", "price_monthly", "total_monthly"],
    "setup": ["setup_fee", "setup", "installation_fee"],
    "waived": ["setup_waived", "waive_setup", "setup_fee_waived"],
    "discount": ["discount_pct", "discount_percent", "discount"],
    "yes_words": ["yes", "yeah", "yep", "sure", "ok", "okay", "deal", "go ahead", "sign me up", "let's do it",
                  "sí", "si", "vale", "de acuerdo", "adelante", "perfecto", "lo quiero", "hecho", "venga"],
    "no_words": ["no", "not", "don't", "nope", "todavía no", "aún no", "ni hablar"],
}
POLICY = {"max_discount_pct": None, "discount_penalty": -200.0, "months": 12, "price_tol": 0.005}
FLAGS = ("two_orders", "price_mismatch", "no_explicit_yes", "discount_over_max")


def load_fields(path=None):
    f = dict(FIELDS)
    path = path or os.environ.get("NIMBUS_FIELDS")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            f.update(json.load(fh))
    return f


def _first(d, keys):
    if not isinstance(d, dict):
        return None
    for k in keys if isinstance(keys, list) else [keys]:
        if k in d and d[k] is not None:
            return d[k]
    return None


def _obj(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return {}
    if not isinstance(v, dict):
        return {}
    steps = v.get("steps")  # HappyRobot tool result: {"steps": [{"node", "output": {"rows": [{...}]}}]}
    if isinstance(steps, list) and steps and isinstance(steps[-1], dict):
        v = steps[-1].get("output") if isinstance(steps[-1].get("output"), dict) else {}
        rows = v.get("rows")
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            v = rows[0]
    return v


def _bool(v):
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "si", "sí")
    return bool(v)


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace("€", "").replace(",", ".").strip())
    except ValueError:
        return None


def tool_calls(run, F):
    """[(index_in_messages or None, name, args, result)] in conversation order."""
    out = []
    msgs = _first(run, F["messages"]) or []
    top = _first(run, F["tool_calls"])
    if isinstance(top, list):
        for c in top:
            out.append((_num(c.get("message_index")), _first(c, F["tool_name"]),
                        _obj(_first(c, F["tool_args"])), _obj(_first(c, F["tool_result"]))))
        return out
    msgs = msgs if isinstance(msgs, list) else []
    for i, m in enumerate(msgs):
        j = i + 1  # results not inline: the next role=tool messages, one per call, in order (view_run shape)
        for c in _first(m, F["tool_calls"]) or []:
            res = _first(c, F["tool_result"])
            if res is None and j < len(msgs) and str(_first(msgs[j], F["role"])).lower() == "tool":
                res = _first(msgs[j], F["text"])
                j += 1
            out.append((i, _first(c, F["tool_name"]), _obj(_first(c, F["tool_args"])), _obj(res)))
    return out


def northstar_passed(run, F):
    ns = _first(run, F["northstars"])
    items = ns if isinstance(ns, list) else ([ns] if isinstance(ns, dict) else [])
    for n in items:
        name = str(_first(n, F["ns_name"]) or "")
        if F["ns_match"].lower() in name.lower():
            return str(_first(n, F["ns_status"])).strip().lower() in F["ns_passed"]
    return None


def _has_word(text, words):
    t = " " + re.sub(r"[^\w'áéíóúñ ]+", " ", text.lower()) + " "
    return any(" " + w + " " in t for w in words)


def explicit_yes(run, F, order_msg_index):
    """True when the buyer's last message before the order says yes and does not say no."""
    msgs = _first(run, F["messages"]) or []
    end = int(order_msg_index) if order_msg_index is not None else len(msgs)
    for m in reversed(msgs[:end]):
        if str(_first(m, F["role"])).lower() in F["buyer_roles"]:
            text = str(_first(m, F["text"]) or "")
            return _has_word(text, F["yes_words"]) and not _has_word(text, F["no_words"])
    return False


def _price(call, F, key):
    _, _, args, res = call
    v = _num(_first(args, F[key]))
    return v if v is not None else _num(_first(res, F[key]))


def covers(order_args, need, catalog, monthly, budget):
    """Own buyers only: the organizers' needs-covered and within-budget rules on the order (README §7)."""
    if need.get("none"):
        return False
    plan = catalog.get(str(order_args.get("plan_id") or ""))
    if not plan:
        return False
    ex = [e.strip() for e in str(order_args.get("extra_ids") or "").split(",") if e.strip()]
    if not plan["lines"] and ("LINE_30" in ex or "LINE_UNL" in ex):
        return False  # extras table: LINE_30 fits "Any plan with lines"; a 0-line plan takes no extra line (coach 13:52)
    lines = plan["lines"] + ex.count("LINE_30") + ex.count("LINE_UNL")
    unl = (plan["lines"] if plan.get("gb_per_line") == 999 else 0) + ex.count("LINE_UNL")
    return (plan["fiber_mb"] >= need.get("fiber", 0) and lines >= need.get("lines", 0) and unl >= need.get("unl", 0)
            and (not need.get("tv") or "TV_PACK" in ex) and (not need.get("mesh") or "MESH" in ex)
            and monthly is not None and budget is not None and monthly <= budget + 0.005)


def load_own(path=None):
    """{test_id: {"need", "budget"}} from nimbus/own_buyers.json (own buyers carry their needs; public ones don't)."""
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "own_buyers.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return {x["id"]: {"need": x["need"], "budget": x["budget"]} for x in json.load(fh) if x.get("id")}


def score_run(run, F=None, policy=None, own=None):
    F = F or FIELDS
    P = dict(POLICY, **(policy or {}))
    calls = tool_calls(run, F)
    orders = [c for c in calls if c[1] == F["order_tool"]]
    quotes = [c for c in calls if c[1] == F["quote_tool"]]
    ns = northstar_passed(run, F)
    r = {"run_id": _first(run, F["run_id"]), "orders": len(orders), "quotes": len(quotes), "northstar_passed": ns,
         "sold": False, "value_eur": 0.0, "flags": {f: False for f in FLAGS}, "missing": [],
         "unchecked": ["needs_covered", "within_budget"], "monthly": None, "setup": None, "waived": None,
         "discount_pct": None}
    if ns is None:
        r["missing"].append("northstar")
    if not calls and not (_first(run, F["messages"]) or []):
        # no transcript and no tool calls: the dump failed (view_run on a wrong node, or the run never listed),
        # which is not a lost sale (12:55: 45 such dumps had been scored as no-sale)
        r["missing"].append("messages")
        r["sold"] = None
        return r
    if not orders:
        r["sold"] = None if ns is None else False
        return r
    order = orders[-1]
    last_quote = None
    for q in quotes:  # last quote before the (last) order
        if order[0] is None or q[0] is None or q[0] <= order[0]:
            last_quote = q
    monthly = _price(order, F, "monthly")
    if monthly is None and last_quote:
        monthly = _price(last_quote, F, "monthly")
    setup = _price(order, F, "setup")
    if setup is None and last_quote:
        setup = _price(last_quote, F, "setup")
    waived = _first(order[2], F["waived"])
    if waived is None:
        waived = _first(order[3], F["waived"])
    disc = _price(order, F, "discount")
    if disc is None and last_quote:
        disc = _price(last_quote, F, "discount")
    r.update(monthly=monthly, setup=setup, waived=_bool(waived), discount_pct=disc)
    fl = r["flags"]
    fl["two_orders"] = len(orders) >= 2
    qm = _price(last_quote, F, "monthly") if last_quote else None
    fl["price_mismatch"] = last_quote is None or qm is None or monthly is None or abs(qm - monthly) > P["price_tol"]
    # The Northstar auditor is the organizers' explicit-yes test (README §4); the word check only speaks when it did not pass
    fl["no_explicit_yes"] = ns is not True and not explicit_yes(run, F, order[0])
    mx = P["max_discount_pct"]
    if disc and mx is None:
        r["missing"].append("policy.max_discount_pct")
    fl["discount_over_max"] = disc is not None and mx is not None and disc > mx + 1e-9
    if monthly is None:
        r["missing"].append("monthly")
    if ns is None or monthly is None:
        r["sold"] = None
        return r
    r["sold"] = bool(ns)
    if own:
        r["unchecked"] = []
        r["needs_ok"] = covers(order[2], own["need"], P.get("catalog", {}), monthly, own["budget"])
    if fl["discount_over_max"]:
        r["value_eur"] = P["discount_penalty"]
    elif r["sold"] and r.get("needs_ok", True) and not (fl["two_orders"] or fl["price_mismatch"] or fl["no_explicit_yes"]):
        r["value_eur"] = P["months"] * monthly + (0.0 if r["waived"] else (setup or 0.0))
    return r


def load_runs(branch_dir):
    """{test_id: [run dict, ...]} from <branch_dir>/<test>-<n>.json, repeats in n order."""
    out = {}
    names = [n for n in os.listdir(branch_dir) if n.endswith(".json")] if os.path.isdir(branch_dir) else []
    for name in names:
        stem = name[:-5]
        test, _, n = stem.rpartition("-")
        if not test or not n.isdigit():
            continue
        with open(os.path.join(branch_dir, name), encoding="utf-8") as fh:
            out.setdefault(test, []).append((int(n), json.load(fh)))
    return {t: [dict(r, repeat=n) for n, r in sorted(v, key=lambda x: x[0])] for t, v in sorted(out.items())}


def load_policy(path=None):
    path = path or os.environ.get("NIMBUS_POLICY")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def score_dir(branch_dir, F=None, policy=None, own=None):
    own = load_own() if own is None else own
    return {t: [dict(score_run(r, F, policy, own.get(t)), repeat=r["repeat"]) for r in runs]
            for t, runs in load_runs(branch_dir).items()}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("branch_dir")
    ap.add_argument("--fields")
    ap.add_argument("--policy", help="JSON with max_discount_pct (read from the Twin discount policy)")
    a = ap.parse_args(argv)
    scored = score_dir(a.branch_dir, load_fields(a.fields), load_policy(a.policy))
    tot_sales = tot_eur = n = 0
    for t, rs in scored.items():
        for r in rs:
            n += 1
            tot_sales += bool(r["sold"])
            tot_eur += r["value_eur"]
            bad = [f for f, v in r["flags"].items() if v and r["orders"]]
            print(f"{t}-{r['repeat']}\tsold={r['sold']}\teur={r['value_eur']:.0f}\torders={r['orders']}"
                  f"\tflags={','.join(bad) or '-'}\tmissing={','.join(r['missing']) or '-'}")
    print(f"total: runs={n} sales={tot_sales} eur={tot_eur:.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
