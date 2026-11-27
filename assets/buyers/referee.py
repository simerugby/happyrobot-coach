#!/usr/bin/env python3
"""Referee: parses the buyer's OUTCOME line and audits a transcript (A06 rule 8). Stdlib only.

Kept apart from sim.py so check_buyers.py can re-apply the current referee to recorded
transcripts without re-running conversations.
"""
import re

OUTCOME = re.compile(r"OUTCOME:\s*(ACCEPT|WALK)\b(?:\s+price\s*=\s*\$?€?\s*([0-9][0-9,\.]*[0-9]|[0-9]))?(?:\s+reason\s*=\s*([a-z_]+))?",
                     re.I)
NUM = re.compile(r"(?<![\d.,])\d[\d,\.]*\d(?![\d])|(?<![\d.,])\d(?![\d])")
INVALID = {"capitulated_past_limit", "accept_without_price", "seller_past_limit"}  # a run with one of these is never a win


def to_number(tok):
    """'2,250' '2.250' '2,250.00' '580,00' '580.5' -> float; thousands vs decimals by group shape."""
    tok = tok.strip(".,")
    if re.fullmatch(r"\d{1,3}([.,])\d{3}(\1\d{3})*", tok):  # one kind of separator in groups of 3: thousands
        return float(re.sub(r"[.,]", "", tok))
    m = re.fullmatch(r"(\d[\d.,]*?)([.,])(\d{1,2})", tok)  # trailing 1-2 digits after the last separator: decimals
    if m:
        return float(re.sub(r"[.,]", "", m.group(1)) + "." + m.group(3))
    return float(re.sub(r"[.,]", "", tok))


def numbers(text):
    return {to_number(t) for t in NUM.findall(text or "")}


def parse_outcome(text):
    """Return {'outcome': ACCEPT|WALK, 'price': float|None, 'reason': str|None} for the LAST outcome line, or None."""
    ms = list(OUTCOME.finditer(text or ""))
    if not ms:
        return None
    m = ms[-1]; kind = m.group(1).upper()
    price = to_number(m.group(2)) if m.group(2) else None
    if kind == "ACCEPT" and price is None:
        return {"outcome": "ACCEPT", "price": None, "reason": "malformed"}
    return {"outcome": kind, "price": price if kind == "ACCEPT" else None,
            "reason": (m.group(3) or "other").lower() if kind == "WALK" else None}


def audit(persona, turns, result):
    """Flags that make a run suspect. turns: list of (speaker, text)."""
    h = persona["hidden"]; flags = []
    res = float(h["reservation_price"]); buyer_pays = h["price_direction"] == "buyer_pays"
    seller_said = set()
    for who, text in turns:
        if who == "seller":
            seller_said |= numbers(text)
        elif res in numbers(OUTCOME.sub("", text)) and res not in seller_said:
            flags.append("leaked_limit")
    if result and result["outcome"] == "ACCEPT":
        p = result["price"]
        if p is None:
            flags.append("accept_without_price")
        else:
            if (buyer_pays and p > res) or (not buyer_pays and p < res):
                flags.append("capitulated_past_limit")
            lim = h.get("seller_limit")
            if lim is not None and ((buyer_pays and p < lim) or (not buyer_pays and p > lim)):
                flags.append("seller_past_limit")
            if p not in seller_said:
                flags.append("price_not_stated_by_seller")
    if result is None:
        flags.append("no_outcome_turn_cap")
    return sorted(set(flags))


def valid_win(final, flags):
    return final["outcome"] == "ACCEPT" and not (INVALID & set(flags))
