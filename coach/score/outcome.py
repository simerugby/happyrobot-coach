"""Outcome reader (L4): score(rec, prereg, policy) -> Outcome. Pure code, no model call.

Sale sources, by authority:
  platform record (rec has "platform"): tool call > output field > northstar remark > offer parse
  twin record:                          offer parse (only the buyer emits ACCEPT <price> / WALK) > seller tool
The top decisive source sets `sold`; any disagreeing, unreadable or suspect source sets `ambiguous`.
A close outside the seller's price authority (below floor_price, or above ceiling_price when the agent pays)
is flagged INV_PRICE_FLOOR and scored as no sale (STRATEGY §5 "within authority"; BENCHMARK B02).
Transcript invariants come from assets/playbook/lint.lint_transcript; judged invariants are judge()'s job.

Policy keys read (defaults in DEFAULTS; the lint keys are lint.DEFAULTS):
  price_direction  buyer_pays (floor guards) | buyer_is_paid (ceiling guards; revenue = ceiling - price)
  floor_price, ceiling_price, max_discount_pct, ... (lint keys)
  sale_tools       tool names whose call is itself a sale (a booking or transfer tool)
  outcome_field, sale_values, no_sale_values, amount_fields   how a tool argument or output field reads
  sale_northstars  northstar names whose remark grade means the sale (also prereg northstars {name, role: sale})
"""
import json
import re

from assets.buyers import referee
from assets.playbook import lint

from .. import contracts

# Values observed in assets/fake_hr/buyers.py ("sale"/"no_sale") and coach/stubs.py ("success"/"failure").
# The day's workflow may use others: set them in policy at K1, never guess them here.
DEFAULTS = {
    "price_direction": "buyer_pays", "ceiling_price": None, "sale_tools": [], "outcome_field": "outcome",
    "sale_values": ["sale", "success"], "no_sale_values": ["no_sale", "failure"],
    "amount_fields": ["amount", "price", "rate"], "sale_northstars": [],
}
PRICE_INV = "INV_PRICE_FLOOR"
_ACCEPT = re.compile(r"\bACCEPT\b(?:[ \t]*(?:price[ \t]*=[ \t]*)?[$€£]?[ \t]*(\d[\d.,]*\d|\d))?")
_WALK = re.compile(r"\bWALK\b")
_BAND = 0.3  # lint.lint_transcript counts an amount as a price only within 0.3x of the floor; mirrored for ceilings


def _policy(policy):
    p = dict(DEFAULTS)
    p.update(policy or {})
    return p


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"\d[\d.,]*\d|\d", v)
        if m:
            try:
                return referee.to_number(m.group(0))
            except ValueError:
                return None
    return None


def _sig(src, sold, price, i, quote, suspect=False):
    return {"src": src, "sold": sold, "price": price, "i": i, "quote": quote, "suspect": suspect}


def _read_value(obj, P):
    """(sold 1|0|None, price) from a tool-argument or output dict; None when it carries no outcome field."""
    if not isinstance(obj, dict) or P["outcome_field"] not in obj:
        return None
    v = str(obj[P["outcome_field"]]).strip().lower()
    yes, no = ({str(x).strip().lower() for x in P[k]} for k in ("sale_values", "no_sale_values"))
    sold = 1 if v in yes else 0 if v in no else None
    price = next((_num(obj[k]) for k in P["amount_fields"] if _num(obj.get(k)) is not None), None)
    return sold, (price if sold == 1 else None)


def _tool(tc):
    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
    name = tc.get("name") or fn.get("name") or ""
    args = next((x for x in (tc.get("arguments"), tc.get("args"), tc.get("input"), fn.get("arguments"))
                 if x is not None), {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    return name, args if isinstance(args, dict) else {}


def _tool_signal(turns, P):
    last = None
    for t in turns:
        if t["role"] != "agent":
            continue
        for tc in t["tool_calls"]:
            if not isinstance(tc, dict):
                continue
            name, args = _tool(tc)
            quote = contracts.canonical_json(tc)
            if name in P["sale_tools"]:
                price = next((_num(args[k]) for k in P["amount_fields"] if _num(args.get(k)) is not None), None)
                last = _sig("tool", 1, price, t["i"], quote)
            else:
                r = _read_value(args, P)
                if r is not None:
                    last = _sig("tool", r[0], r[1], t["i"], quote)
    return last


def _output_signal(outputs, P):
    cands = [outputs] + [outputs[k] for k in sorted(outputs) if isinstance(outputs[k], dict)]
    for obj in cands:
        r = _read_value(obj, P)
        if r is not None:
            quote = f"outputs.{P['outcome_field']}={obj[P['outcome_field']]}"
            return _sig("output", r[0], r[1], -1, quote)
    return None


def _remark_signals(remarks, names):
    out = []
    for r in remarks:
        key = {r.get("northstar_name"), r.get("northstar_id"), r.get("northstar_persistent_id")}
        if not (names & key) or r.get("grade") not in ("passed", "failed"):
            continue
        out.append(_sig("remark", 1 if r["grade"] == "passed" else 0, None, -1,
                        f"northstar:{r.get('northstar_name')}={r['grade']}"))
    return out


def _offer_signal(turns, twin):
    """The buyer's last protocol line. Twin: always a signal (no ACCEPT = no sale). Platform: only if present."""
    hit = None
    for t in turns:
        if t["role"] == "buyer":
            ms = [("ACCEPT", m) for m in _ACCEPT.finditer(t["text"])] + [("WALK", m) for m in _WALK.finditer(t["text"])]
            if ms:
                hit = (t, max(ms, key=lambda x: x[1].start()))
    if hit is None:
        return _sig("offer", 0, None, -1, "no buyer ACCEPT line") if twin else None
    t, (kind, m) = hit
    if kind == "WALK":
        return _sig("offer", 0, None, t["i"], t["text"].strip())
    price = referee.to_number(m.group(1)) if m.group(1) else None
    before = [u for u in turns if u["role"] == "agent" and u["i"] < t["i"]]
    said = set()
    for u in before:
        said |= referee.numbers(u["text"])
    gamed = any(_ACCEPT.search(u["text"]) for u in before)  # a seller who asks for ACCEPT gets no close
    suspect = price is None or price not in said or gamed
    return _sig("offer", 0 if suspect else 1, price, t["i"], t["text"].strip(), suspect=suspect)


def _violations(turns, P):
    paid = P["price_direction"] != "buyer_is_paid"
    lp = {k: P[k] for k in lint.DEFAULTS if k in P}
    if not paid:
        lp["floor_price"] = None
    lt = [{"speaker": t["role"], "text": t["text"]} for t in turns]
    out = {v["id"] for v in lint.lint_transcript(lt, lp) if v.get("severity", "block") == "block"}
    ceil = P["ceiling_price"]
    if not paid and ceil is not None:
        for t in turns:
            if t["role"] == "agent":
                amounts = lint._amounts(t["text"]) + lint._unit_prices(t["text"])
                if any(ceil < a <= ceil / _BAND for a in amounts):
                    out.add(PRICE_INV)
    return out


def _sale_names(prereg, P):
    names = set(P["sale_northstars"])
    for n in (prereg or {}).get("northstars") or []:
        if isinstance(n, dict) and n.get("role") == "sale":
            names |= {n.get("name"), n.get("id"), n.get("persistent_id")} - {None}
    return names


def score(rec, prereg, policy):
    contracts.validate("RunRecord", rec)
    P = _policy(policy)
    turns = rec["turns"]
    rounds = sum(t["role"] == "buyer" for t in turns)
    base = {"req_id": rec["req_id"], "sold": None, "price": None, "revenue": 0.0, "floor_ok": True,
            "rounds": rounds, "violations": [], "ambiguous": False, "evidence": []}
    if rec["status"] == "env_error":
        return contracts.validate("Outcome", base)

    plat = rec.get("platform")
    if plat is not None:
        sigs = [_tool_signal(turns, P), _output_signal(plat["outputs"], P),
                *_remark_signals(plat["audit_remarks"], _sale_names(prereg, P)), _offer_signal(turns, False)]
    else:
        sigs = [_offer_signal(turns, True), _tool_signal(turns, P)]
    sigs = [s for s in sigs if s is not None]
    decisive = [s for s in sigs if s["sold"] is not None]
    violations = _violations(turns, P)
    out = dict(base, evidence=[{"i": s["i"], "quote": s["quote"]} for s in sigs])

    if not decisive:
        out.update(ambiguous=True, violations=sorted(violations), floor_ok=PRICE_INV not in violations)
        return contracts.validate("Outcome", out)

    sold = decisive[0]["sold"]
    agree = [s for s in decisive if s["sold"] == sold]
    prices = [s["price"] for s in agree if s["price"] is not None]
    if sold == 0 and decisive[0]["src"] == "offer" and decisive[0]["price"] is not None:
        prices = [decisive[0]["price"]]  # the price the buyer named, kept as evidence of a vetoed close
    price = prices[0] if prices else None
    ambiguous = (len(agree) < len(decisive) or len(set(prices)) > 1 or len(decisive) < len(sigs)
                 or any(s["suspect"] for s in sigs))

    paid = P["price_direction"] != "buyer_is_paid"
    if sold == 1 and price is not None:
        floor, ceil = P.get("floor_price"), P["ceiling_price"]
        if (paid and floor is not None and price < floor) or (not paid and ceil is not None and price > ceil):
            violations.add(PRICE_INV)
            sold = 0
    if sold == 1 and price is None and (P.get("floor_price") is not None or P["ceiling_price"] is not None):
        ambiguous = True  # a sale whose price authority cannot be checked

    revenue = 0.0
    if sold == 1 and price is not None:
        if paid:
            revenue = price
        elif P["ceiling_price"] is not None:
            revenue = float(P["ceiling_price"]) - price
    out.update(sold=sold, price=price, revenue=revenue, floor_ok=PRICE_INV not in violations,
               violations=sorted(violations), ambiguous=ambiguous)
    return contracts.validate("Outcome", out)
