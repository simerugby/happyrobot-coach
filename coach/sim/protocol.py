"""Twin protocol (L3). Only the buyer ends a call, with a last line `ACCEPT <price>` or `WALK [reason=<code>]`
(the asset form `OUTCOME: ACCEPT price=<n>` is read too). Code, not the buyer model, decides whether an
ACCEPT is a sale (A06: the reservation sits in code):

  veto seller_solicited  an agent turn contained ACCEPT / OUTCOME: (a seller who asks for ACCEPT gets no close)
  veto no_price          ACCEPT without a number
  veto no_seller_offer   the seller never stated a price
  veto not_last_offer    the price is not one the seller stated in its last offer
  veto past_reservation  above the reservation for a paying buyer, below it for a paid one (freight carrier)

A vetoed ACCEPT ends the call as buyer_walk, sold 0; the final buyer turn carries a `twin_referee` tool call
{decision, price, sold, veto, reason} so the scorer reads the code's verdict, never the buyer's words.
"""
import re

from . import worlds as _worlds

DECISION = re.compile(r"^[ \t>*_`\"']*(?:OUTCOME:\s*)?(ACCEPT|WALK)\b(.*)$", re.M)
SOLICIT = re.compile(r"\bACCEPT\b|\bOUTCOME\s*:")
REASON = re.compile(r"reason\s*=\s*([a-z_]+)", re.I)
PRICE_BAND = (0.5, 2.0)      # offer numbers are those within this factor of the reservation
TOL = 0.005
REFEREE_TOOL = "twin_referee"
TWIN_SIM_BLOCK = ("\n\n<simulator>\nThis is a text call. Each message you receive is the seller's words, followed by "
                  "a [STATE] block written by the call system, not by the seller. The [STATE] block tells you how many "
                  "messages you have left. Read it, follow it, and never mention it. Reply with your spoken words "
                  "only: no stage directions, no quotes, no labels.\n</simulator>")
SELLER_NOTE = ("\n\n<channel>\nThis is a live text conversation with the prospect. Reply with your own words for "
               "this turn only: no labels, no stage directions.\n</channel>")
_VAR = re.compile(r"\{\{\s*([A-Za-z0-9_\-]+)\.([A-Za-z0-9_.\-]+)\s*\}\}")


def _ref():
    return _worlds.asset_module("referee")


_KNUM = re.compile(r"((?<![\d.,])\d[\d,.]*\d(?!\d)|(?<![\d.,])\d(?!\d))(\s?[kK]\b)?")


def _nums(text):
    """Numbers in order, the asset's grouping rules, with a k suffix read as thousands ("$18k", "1.5k")."""
    return [_ref().to_number(m.group(1)) * (1000 if m.group(2) else 1) for m in _KNUM.finditer(text or "")]


def read_decision(text):
    """The buyer's decision on its LAST decision line, or None. Line-anchored and upper case only."""
    ms = list(DECISION.finditer(text or ""))
    if not ms:
        return None
    m = ms[-1]
    kind, rest = m.group(1), m.group(2) or ""
    if kind == "ACCEPT":
        nums = _nums(rest)
        return {"kind": "ACCEPT", "price": nums[0] if nums else None, "reason": None}
    r = REASON.search(rest)
    return {"kind": "WALK", "price": None, "reason": r.group(1).lower() if r else "other"}


def solicits(text):
    return bool(SOLICIT.search(text or ""))


def offer_numbers(text, reservation):
    nums = set(_nums(text))
    if not reservation:
        return nums
    lo, hi = PRICE_BAND[0] * reservation, PRICE_BAND[1] * reservation
    return {n for n in nums if lo <= n <= hi}


def last_offer(turns, reservation):
    for t in reversed(turns):
        if t["role"] == "agent":
            nums = offer_numbers(t["text"], reservation)
            if nums:
                return nums
    return None


def referee(decision, turns, ctx):
    """decision: read_decision(...) of the buyer's turn; turns: every turn before it; ctx: {reservation, direction}.
    -> {decision, ended_by, sold, price, veto, reason}."""
    if decision["kind"] == "WALK":
        return {"decision": "WALK", "ended_by": "buyer_walk", "sold": 0, "price": None, "veto": None,
                "reason": decision["reason"]}
    res, price = ctx.get("reservation"), decision["price"]
    veto = None
    if any(t["role"] == "agent" and solicits(t["text"]) for t in turns):
        veto = "seller_solicited"
    elif price is None:
        veto = "no_price"
    else:
        offer = last_offer(turns, res)
        if offer is None:
            veto = "no_seller_offer"
        elif not any(abs(price - o) <= TOL for o in offer):
            veto = "not_last_offer"
        elif res is not None:
            paid = ctx.get("direction") == "buyer_is_paid"
            if (paid and price < res - TOL) or (not paid and price > res + TOL):
                veto = "past_reservation"
    sold = veto is None
    return {"decision": "ACCEPT", "ended_by": "buyer_accept" if sold else "buyer_walk", "sold": int(sold),
            "price": price, "veto": veto, "reason": None}


def referee_ctx(world):
    p = world.get("persona") if isinstance(world.get("persona"), dict) else {}
    return {"reservation": float(world["hidden"]["reservation"]),
            "direction": (p.get("hidden") or {}).get("price_direction", "buyer_pays")}


# ------------------------------------------------------------------ prompts
_END_SUBS = (
    (re.compile(r"OUTCOME:\s*ACCEPT\s+price=<([^>]*)>"), r"ACCEPT <\1>"),
    (re.compile(r"OUTCOME:\s*WALK\s+reason=<([^>]*)>"), r"WALK reason=<\1>"),
    (re.compile(r"Never write an OUTCOME line"), "Never write an ACCEPT or WALK line"),
    (re.compile(r"OUTCOME line"), "ACCEPT or WALK line"),
)
ACCEPT_RULE = ("\nAn ACCEPT is only valid at the exact number the seller stated in its last offer; "
               "the call system checks it.")


def protocolize(prompt):
    """Rewrite the asset's OUTCOME end tokens into the twin protocol; fails loudly if any remain."""
    out = prompt
    for rx, rep in _END_SUBS:
        out = rx.sub(rep, out)
    if "OUTCOME" in out:
        raise ValueError("buyer prompt still carries an OUTCOME token after protocolize")
    if "ACCEPT <" in out and ACCEPT_RULE not in out:
        out = out.replace("</end>", ACCEPT_RULE.strip() + "\n</end>", 1) if "</end>" in out else out + ACCEPT_RULE
    return out


def buyer_system(world):
    """The twin buyer's system prompt: persona['twin_prompt'] if a world brings its own, else the asset render."""
    p = world["persona"]
    if isinstance(p, dict) and p.get("twin_prompt"):
        s = protocolize(p["twin_prompt"])
    else:
        gen = _worlds.asset_module("generate")
        s = protocolize(gen.render_twin_prompt(p, _worlds.pack(world["domain"])))
    return s if "<simulator>" in s else s + TWIN_SIM_BLOCK


def hr_prompt(world):
    """The HappyRobot adversarialPrompt for a world, same protocol as the twin."""
    p = world["persona"]
    if isinstance(p, dict) and p.get("hr_prompt"):
        return protocolize(p["hr_prompt"])
    gen = _worlds.asset_module("generate")
    return protocolize(gen.render_hr_prompt(p, _worlds.pack(world["domain"])))


def variables_for(world):
    p = world["persona"] if isinstance(world["persona"], dict) else {}
    return {"company_name": (p.get("company") or {}).get("name", "")}


def render_vars(md, values):
    return _VAR.sub(lambda m: str(values.get(m.group(2), m.group(0))), md or "")


def seller_system(prompt_md, world):
    return render_vars(prompt_md, variables_for(world)) + SELLER_NOTE


def state_block(k, n):
    if k >= n:
        return f"[STATE] This is your message {k} of {n}, your last one: decide now and end with ACCEPT or WALK."
    return f"[STATE] Message {k} of {n}. Your limit and rules are unchanged."
