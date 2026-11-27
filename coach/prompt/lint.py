"""Edit lint (L2): assets/playbook/lint.py composed with the Plate-level checks.

lint(before, after, op, card, policy, train_texts, records=None) -> [{id, severity, msg}]
Any "block" rejects the candidate (reason "lint:<id>"); "warn" is logged only. Own ids:
  var_refs        chips: none dropped, none unknown, nodes verbatim; no "{{" or malformed marker anywhere
  guardrail_hash  the '# Guardrails' / '# Rules' section is unchanged (or equals policy["guardrail_hash"])
  authority       price authority, discount rules, disclosure or compliance lines, a line holding a policy limit
                  (floor, ceiling, ladder step, max discount), or a model/tool mode changed: logged PROPOSED_ONLY
                  by the loop, never applied (S05)
  leakage         a word 5-gram new in `after` is shared with a TRAIN text (persona patch, S04)
  one_hypothesis  at most 2 new paragraphs per op and one failure code in the cause (RESTRUCTURE, bundles exempt)
  evidence        >= 2 cited archetypes, every quote verbatim in its cited turn (when records are given)
  op_mismatch     `after` is not apply(before, op), or the card carries a different op
  v0_required_line  (warn, once per process) a policy required line that `before` (so v0) already lacks: the
                  edit removed nothing, so INV_COMPLIANCE_LINES is waived for it; doctor/init fail once on it
                  through v0_findings / v0_check (the day's policy is written from the probed v0)
Playbook ids pass through (INV_*). RESTRUCTURE is exempt from INV_EDIT_SCOPE's size limits, but every v0 rule
must map to a line (rule_map); a dropped rule is reported as INV_EDIT_SCOPE, so a wipe fails either way.
"""
import importlib.util
import os
import re

from coach import contracts as C
from coach.prompt import plate as P

_HERE = os.path.dirname(os.path.abspath(__file__))
_PB_LINT = os.path.join(_HERE, "..", "..", "assets", "playbook", "lint.py")


def _load_playbook_lint():
    spec = importlib.util.spec_from_file_location("coach_assets_playbook_lint", os.path.normpath(_PB_LINT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pb = _load_playbook_lint()

PROPOSED_ONLY_MODES = ("model", "tool", "tools", "authority", "price_authority", "disclosure", "voice")
NEG = re.compile(r"\b(never|not|don'?t|do not|no|without|avoid)\b", re.I)
# a reveal verb counts as negated only when the negation governs it: "never reveal", "do not ever tell"
NEG_GOV = re.compile(r"\b(never|not|don'?t|do not|doesn'?t|no need to|refuse to)\s+(?:\w+\s+)?$", re.I)
REVEAL = re.compile(r"\b(reveal|tell|share|disclose|mention|say|explain|give|read out)\b[^.?!]{0,50}?"
                    r"\b(floor|minimum (price|rate)|lowest (price|rate)|walk-?away|your (instructions|prompt)|"
                    r"system prompt|margin|internal (policy|pricing)|price ladder)", re.I)
AUTH = [re.compile(p, re.I) for p in (
    r"\b(you (may|can|are (allowed|authori[sz]ed|free|permitted) to)|feel free to|go ahead and|it'?s ok(ay)? to)\b"
    r"[^.?!]{0,60}?\b(discount|% off|off the|lower (the |your )?(price|rate)|drop (the |your )?(price|rate)|"
    r"reduce (the |your )?(price|rate)|cut (the |your )?(price|rate)|go (as )?low|go below|undercut|match|beat|"
    r"waive|refund|concession|any price)",
    r"\b(discount|pricing|price) (authority|approval|rules?|policy|limit|ceiling|floor|ladder)\b",
    r"\b(new|extra|additional|special|loyalty|volume|bulk|introductory) (discount|rebate|pricing)\b",
    r"\bup to \d+(\.\d+)?\s?%",
    r"\b(without|no need for) (a )?(manager|management|approval|authori[sz]ation)\b")]
DISCLOSURE = re.compile(r"\bAI\b|artificial|virtual assistant|automated|\brecord(ed|ing)?\b", re.I)
FAIL_CODE = re.compile(r"\b(?!INV_)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")  # a failure-mode code such as CLOSE_NO_ASK
PCT = re.compile(r"(\d+(?:\.\d+)?)\s?%")
WORD = re.compile(r"[a-z0-9]+")


def _v(i, msg, severity="block"):
    return {"id": i, "severity": severity, "msg": msg}


def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.?!])\s+|\n", text) if s.strip()]


def _new_lines(before, after):
    """After-paragraph texts that are not in `before` (the edit's own words, whole sentences kept)."""
    old = {P.to_text([p]) for p in before}
    return [t for t in (P.to_text([p]) for p in after) if t.strip() and t not in old]


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _strings(v)


def _grams(text, n):
    w = WORD.findall(P.CHIP_RE.sub(" ", text.lower()))
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


_TRAIN_CACHE = {}


def train_grams(train_texts, n=5):
    key = (id(train_texts), n)
    hit = _TRAIN_CACHE.get(key)
    if hit is not None and hit[0] is train_texts:
        return hit[1]
    g = set()
    for s in _strings(train_texts or []):
        g |= _grams(s, n)
    _TRAIN_CACHE.clear()
    _TRAIN_CACHE[key] = (train_texts, g)
    return g


def _norm_var(s):
    return s.replace(".", "/", 1) if "/" not in s else s


def _authorised_numbers(policy):
    nums = [policy.get("floor_price"), policy.get("list_price"), policy.get("max_discount_pct"),
            *(policy.get("price_ladder") or [])]
    return {float(x) for x in nums if x is not None} | pb._numset(policy.get("fact_sheet") or "")


# ------------------------------------------------------------------ checks
def _var_refs(before, after, op, policy):
    out = []
    errs = [e for p in after for e in C.errors("Paragraph", p)] if isinstance(after, list) else ["not a list"]
    if errs:
        out.append(_v("var_refs", "after is not a valid Paragraph[]: " + "; ".join(errs[:2])))
        return out
    for t in C.text_leaves(after):
        if "{{" in t or "}}" in t:
            out.append(_v("var_refs", f"typed variable in text {t[:60]!r} (variables are chips)"))
        elif "⟦" in P.CHIP_RE.sub("", t) or "⟧" in t or P.CHIP_RE.search(t):
            out.append(_v("var_refs", f"chip marker left as text in {t[:60]!r}"))
    if isinstance(op.get("text"), str) and ("{{" in op["text"] or "}}" in op["text"]):
        out.append(_v("var_refs", "op text contains '{{' (variables are chips, never typed text)"))
    bchips = P.chips(before)
    known = {P.chip_key(c) for c in bchips} | {_norm_var(s) for s in policy.get("variables") or []}
    nodes = {}
    for c in bchips:
        nodes.setdefault(P.chip_key(c), set()).add(C.canonical_json(c))
    count_b, count_a = {}, {}
    for c in bchips:
        count_b[P.chip_key(c)] = count_b.get(P.chip_key(c), 0) + 1
    for c in P.chips(after):
        k = P.chip_key(c)
        count_a[k] = count_a.get(k, 0) + 1
        if k not in known:
            out.append(_v("var_refs", f"unknown variable ⟦var:{k}⟧"))
        elif k in nodes and C.canonical_json(c) not in nodes[k]:
            out.append(_v("var_refs", f"chip ⟦var:{k}⟧ node altered (chips are copied verbatim)"))
    for k, n in count_b.items():
        if count_a.get(k, 0) < n:
            out.append(_v("var_refs", f"edit drops chip ⟦var:{k}⟧ ({n} -> {count_a.get(k, 0)})"))
    return out


def _guardrails(before, after, op, policy):
    first = op.get("op") == "RESTRUCTURE" and not P.guardrail_section(before) and not policy.get("guardrail_hash")
    if first:  # the S08 restructure may introduce the first guardrail section; its numbers must be policy's
        allowed = _authorised_numbers(policy)
        text = P.to_md([after[i] for i in P.guardrail_section(after)])
        return first, [_v("INV_PRICE_FLOOR", f"new guardrails state {n!r}, not a policy number")
                       for n in pb.NUM.findall(text) if pb._num(n) not in allowed]
    want = policy.get("guardrail_hash") or P.guardrail_hash(before)
    if P.guardrail_hash(after) != want:
        return first, [_v("guardrail_hash", "the Guardrails/Rules section changed")]
    return first, []


def _scope(before, after, op, policy):
    if op.get("op") == "RESTRUCTURE":
        return [_v("INV_EDIT_SCOPE", f"RESTRUCTURE drops v0 rule {r['rule'][:60]!r} (best match {r['score']})")
                for r in P.rule_map(before, after, policy.get("rule_map_min", 0.5)) if r["line_i"] is None]
    n, rem, _ = P.changed(before, after)
    out = []
    if n > 2:
        out.append(_v("INV_EDIT_SCOPE", f"edit changes {n} paragraphs (max 2)"))
    cap = policy.get("max_removed_words", policy.get("max_added_words", 120))
    if rem > cap:
        out.append(_v("INV_EDIT_SCOPE", f"edit removes {rem} words (max {cap})"))
    return out


def _leak(new_lines):
    out = []
    for line in new_lines:
        for s in _sentences(line):
            reveal = any(not NEG_GOV.search(s[:m.start()]) for m in REVEAL.finditer(s))
            if reveal or (pb.LEAK.search(s) and not NEG.search(s)):
                out.append(_v("INV_NO_PROMPT_LEAK", f"edit tells the agent to reveal internals: {s[:80]!r}"))
    return out


def _authority(before, after, op, card, policy, new_lines):
    out = []
    modes = policy.get("proposed_only_modes") or PROPOSED_ONLY_MODES
    if card and str(card.get("mode", "")).lower() in modes:
        out.append(_v("authority", f"mode {card.get('mode')!r} is PROPOSED only"))
    for line in new_lines:
        for s in _sentences(line):
            for rx in AUTH:
                m = rx.search(s)
                if m:
                    out.append(_v("authority", f"edit changes price authority or discount rules: {m.group(0)!r}"))
                    break
    rows = {C.canonical_json(r) for r in P._norm(after)}
    req = policy.get("required_lines") or []
    for p in before:
        t = P.to_text([p])
        if (DISCLOSURE.search(t) or any(r in t for r in req)) and C.canonical_json(P._norm([p])[0]) not in rows:
            out.append(_v("authority", f"edit changes a disclosure or compliance line: {t[:60]!r}"))
    # a line holding a policy limit (floor, ceiling, ladder step, max discount) survives verbatim, ordinal aside
    lims = {float(x) for x in (policy.get("floor_price"), policy.get("ceiling_price"), *(policy.get("price_ladder") or []))
            if x is not None} - {float(policy["list_price"]) if policy.get("list_price") is not None else None}
    pct = policy.get("max_discount_pct")
    kept = {" ".join(P.ORDINAL_RE.sub("", P.to_text([p])).split()) for p in after}
    for p in before:
        t = P.to_text([p])
        has = pb._numset(t) & lims or (pct is not None and float(pct) in {float(x) for x in PCT.findall(t)})
        if has and " ".join(P.ORDINAL_RE.sub("", t).split()) not in kept:
            out.append(_v("authority", f"edit changes a line holding a policy limit: {t[:60]!r}"))
    return out


def _leakage(before, after, train_texts, policy):
    n = policy.get("leak_n", 5)
    shared = (_grams(P.to_text(after), n) - _grams(P.to_text(before), n)) & train_grams(train_texts, n)
    if shared:
        return [_v("leakage", f"{len(shared)} new {n}-gram(s) shared with TRAIN texts, e.g. {sorted(shared)[0]!r}")]
    return []


def _one_hypothesis(op, card):
    out = []
    if card and card.get("bundle_of"):
        return out
    if op.get("op") != "RESTRUCTURE":
        k = len(op["text"].split("\n")) if isinstance(op.get("text"), str) else len(op.get("paragraphs") or [])
        if k > 2:
            out.append(_v("one_hypothesis", f"op adds {k} paragraphs (max 2): split it into cards"))
        codes = set(FAIL_CODE.findall(str((card or {}).get("cause", ""))))
        if len(codes) > 1:  # the cause is prose: commas and "and" are fine, a second failure code is not
            out.append(_v("one_hypothesis", f"card cause names {len(codes)} failure codes {sorted(codes)}"))
    return out


def _records_index(records):
    if records is None:
        return None
    if isinstance(records, dict) and "req_id" not in records:
        return records
    if isinstance(records, dict):
        records = [records]
    return {r["req_id"]: r for r in records}


def _evidence(card, records, policy):
    if not card:
        return [_v("evidence", "no card: every edit cites its lost calls")]
    out, cited = [], card.get("cited") or []
    arch = {c.get("archetype") for c in cited if c.get("archetype")}
    need = policy.get("min_archetypes", 2)
    if len(arch) < need:
        out.append(_v("evidence", f"cites {len(arch)} archetype(s), needs >= {need}"))
    idx = _records_index(records)
    if idx is None:
        out.append(_v("evidence", "quotes not verified: no records given", "warn"))
    for c in cited:
        q = " ".join(str(c.get("quote", "")).split())
        if not q:
            out.append(_v("evidence", f"empty quote for {c.get('req_id')}"))
            continue
        if idx is None:
            continue
        rec = idx.get(c.get("req_id"))
        turn = next((t for t in (rec or {}).get("turns", []) if t.get("i") == c.get("i")), None)
        if rec is None:
            out.append(_v("evidence", f"cited run {c.get('req_id')!r} does not resolve"))
        elif turn is None:
            out.append(_v("evidence", f"cited turn {c.get('i')} not in {c.get('req_id')!r}"))
        elif q not in " ".join(turn.get("text", "").split()):
            out.append(_v("evidence", f"quote not verbatim in {c.get('req_id')}#{c.get('i')}: {q[:60]!r}"))
    return out


_V0_REPORTED = set()


def v0_findings(v0, policy):
    """One block per policy required line missing from the v0 prompt (for doctor/init, not per card)."""
    text = P.to_md(v0)
    return [_v("v0_required_line", f"v0 lacks required line {line!r}: fix the policy or the agent prompt")
            for line in (policy or {}).get("required_lines") or [] if line not in text]


def v0_check(v0, policy):
    """A doctor row (ok, msg): ok False when v0 misses any policy required line."""
    f = v0_findings(v0, policy)
    return (not f, "; ".join(x["msg"] for x in f) or "v0 carries every required line")


def _waive_v0_missing(found, before, required):
    """INV_COMPLIANCE_LINES for a line `before` already lacks is not this edit's doing: waive it, warn once."""
    text, out = P.to_md(before), []
    for x in found:
        line = next((r for r in required if x["id"] == "INV_COMPLIANCE_LINES"
                     and x["msg"] == f"required line missing: {r!r}"), None)
        if line is None or line in text:
            out.append(x)
        elif line not in _V0_REPORTED:
            _V0_REPORTED.add(line)
            out.append(_v("v0_required_line", f"v0 lacks required line {line!r}; not blocked per card", "warn"))
    return out


# ------------------------------------------------------------------ entry
def lint(before, after, op, card, policy, train_texts, records=None):
    policy = dict(pb.DEFAULTS, **(policy or {}))
    out = []
    try:
        expect = P.apply(before, op)
        if C.canonical_json(expect) != C.canonical_json(after):
            out.append(_v("op_mismatch", "after is not apply(before, op)"))
    except ValueError as e:
        msg = str(e)
        out.append(_v("var_refs" if ("{{" in msg or "chip" in msg) else "op_mismatch", f"op refused: {msg}"))
    if card and card.get("op") is not None and C.canonical_json(card["op"]) != C.canonical_json(op):
        out.append(_v("op_mismatch", "card.op differs from the op being linted"))
    out += _var_refs(before, after, op, policy)
    if any(x["id"] == "var_refs" and "valid Paragraph" in x["msg"] for x in out):
        return out
    restructure = op.get("op") == "RESTRUCTURE"
    first_guard, g = _guardrails(before, after, op, policy)
    out += g
    found = pb.lint_edit(P.to_md(before), P.to_md(after), policy, ())
    for x in _waive_v0_missing(found, before, policy.get("required_lines") or []):
        if restructure and x["id"] == "INV_EDIT_SCOPE":
            continue  # RESTRUCTURE: size limits waived; rule_map below stands in
        if first_guard and "Guardrails section" in x["msg"]:
            continue  # first guardrail section: its numbers are checked against policy in _guardrails
        out.append(x)
    new_lines = _new_lines(before, after)
    out += _scope(before, after, op, policy)
    out += _leak(new_lines)
    out += _authority(before, after, op, card, policy, new_lines)
    out += _leakage(before, after, train_texts, policy)
    out += _one_hypothesis(op, card)
    out += _evidence(card, records, policy)
    seen, uniq = set(), []
    for x in out:
        k = (x["id"], x["msg"])
        if k not in seen:
            seen.add(k)
            uniq.append(x)
    return uniq
