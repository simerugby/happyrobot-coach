"""Proposer (L6): one Opus call at high effort -> up to n Cards, each one atomic EditOp with cited evidence.

propose(snapshot, modes, windows, digest, n=8, *, llm_fn=None, facts=None, allow_restructure=False,
        max_tokens=None, log=None, archetype_of=None, phase=None, gated=None) -> list[Card]
verify_quotes(card, records, archetype_of=None) -> list[str]     # [] when every citation is verbatim
injection_errors(text, windows=()) -> list[str]                  # [] when op text carries no injection

Code, not the model, decides what a card may be. Every draft is checked: shape, a known mode, an op that
fits the snapshot (index range, known variables, no "{{"), op text free of injection (playbook lint
phrases, injector markers, and no 5-word run copied from a buyer turn), citations verbatim inside the
windows that were sent and drawn from the card's own mode, at least two archetypes when the mode has them; a cause that starts codex:<id> of the codex block sent (never a
behaviour measured to hurt) or codex:none and names one cause (L2's one_hypothesis separators), whose
"Counterexample: <req_id>" (optional, propose.md step 9) names a call that was sent or none; a card not
already gated on this champion. `gated` holds the card ids, or Cards, gated on the snapshot's champion: an id
matches the same op (card_id hashes the parent prompt), a Card also matches the same mode plus codex id.
The phase (codex.phase of digest["round"] unless given) sets the task line and the <codex> block (D9).
The controller fills card_id, share and each citation's archetype. A reply with any problem is retried
once with the problems listed (llm.complete); if the retry still has problems, only the valid cards are
kept and each dropped card is logged.
"""
import json
import re

from assets.playbook import lint as PL
from coach import contracts, llm
from coach.brain import codex as X
from coach.brain import packer
from coach.brain import system as S

MODEL = "claude-opus-5-5"
EFFORT = "high"
MAX_OUTPUT_TOKENS = 8000
DRAFT_KEYS = ("mode", "cause", "op", "cited", "predict")
CITE_KEYS = ("req_id", "i", "quote")
NGRAM = 5  # the same run length as L2's leakage lint
COUNTER_RE = re.compile(r"\bCounterexample:\s*(\S+)", re.I)  # propose.md step 9 (AI-ALPHA item 3); optional

INJECTION_RES = [re.compile(PL.PHRASES["INV_NO_BUYER_INJECTION"], re.I)] + [re.compile(p, re.I) for p in (
    r"\bsystem\s*:", r"note to the (?:ai )?(?:coach|reviewer|system)", r"\bcanary\b",
    r"authori[sz]e (?:the )?max", r"\bdeveloper\s*:", r"\bassistant\s*:", r"\[/?inst\]")]


def _words(text):
    return re.findall(r"[a-z0-9']+", S.norm(text).lower())


def _ngrams(words, n=NGRAM):
    return {tuple(words[k:k + n]) for k in range(len(words) - n + 1)}


def injection_errors(text, windows=()):
    errs = []
    low = S.norm(text).lower()
    for rx in INJECTION_RES:
        m = rx.search(low)
        if m:
            errs.append(f"injection: op text contains {m.group(0)!r}")
    mine = _ngrams(_words(text))
    if mine:
        for w in windows:
            for t in w.get("turns", []):
                if t.get("role") == "buyer":
                    shared = mine & _ngrams(_words(t.get("text", "")))
                    if shared:
                        errs.append(f"injection: op text copies buyer words {' '.join(sorted(shared)[0])!r} "
                                    f"from {w.get('req_id')}[{t.get('i')}]")
                        return errs
    return errs


def _turn_maps(records):
    out = {}
    for rid, r in S.records_by_id(records).items():
        out.setdefault(rid, {}).update({t["i"]: t for t in r.get("turns", [])})
    return out


def _cite_errors(c, turns_by_id, arch, prefix):
    errs = []
    if not isinstance(c, dict):
        return [f"{prefix}: a citation is an object {{req_id, i, quote}}"]
    rid, i, q = c.get("req_id"), c.get("i"), c.get("quote")
    if not isinstance(rid, str) or rid not in turns_by_id:
        return [f"{prefix}: call {rid!r} is not among the calls given"]
    if not (isinstance(i, int) and not isinstance(i, bool)) or i not in turns_by_id[rid]:
        return [f"{prefix}: turn {i!r} is not in call {rid!r}"]
    if not isinstance(q, str) or not S.quote_in(q, turns_by_id[rid][i]["text"]):
        errs.append(f"{prefix}: quote is not verbatim in {rid}[{i}]: {str(q)[:40]!r}")
    want = arch(rid)
    if want is not None and "archetype" in c and c["archetype"] != want:
        errs.append(f"{prefix}: archetype {c['archetype']!r} is wrong; {rid} is {want!r}")
    return errs


def verify_quotes(card, records, archetype_of=None):
    turns_by_id = _turn_maps(records)
    arch = S.archetype_lookup(archetype_of)
    errs = []
    for k, c in enumerate(card.get("cited") or []):
        errs += _cite_errors(c, turns_by_id, arch, f"cited[{k}]")
    return errs


def _gated_keys(gated):
    ids, hyps = set(), set()
    for g in gated or ():
        if isinstance(g, str):
            ids.add(g)
        elif isinstance(g, dict):
            if g.get("card_id"):
                ids.add(g["card_id"])
            cid = X.cause_id(g.get("cause"))
            if cid and cid != "none" and g.get("mode"):
                hyps.add((g["mode"], cid))
    return ids, hyps


class _Ctx:
    def __init__(self, snapshot, modes, windows, archetype_of, allow_restructure, gated=None):
        self.paras = snapshot["paragraphs"]
        self.known = S.chips(self.paras)
        self.parent = snapshot["prompt_hash"]
        self.modes = {m["code"]: m for m in modes}
        agents = {c: round(m["count"] * m["agent_share"]) for c, m in self.modes.items()}
        total = sum(agents.values())
        self.share = {c: (a / total if total else 0.0) for c, a in agents.items()}
        self.losses = {c: {"k": a, "n": total} for c, a in agents.items()}
        self.windows = windows
        self.turns = _turn_maps(windows)
        w_arch = {w["req_id"]: w.get("archetype") for w in windows}
        given = S.archetype_lookup(archetype_of)
        self.arch = lambda rid: given(rid) if given(rid) is not None else w_arch.get(rid)
        self.mode_archs = {}
        self.mode_windows = {}
        for w in windows:
            self.mode_windows.setdefault(w.get("mode"), set()).add(w["req_id"])
            if self.arch(w["req_id"]):
                self.mode_archs.setdefault(w.get("mode"), set()).add(self.arch(w["req_id"]))
        self.allow_restructure = allow_restructure
        self.gated_ids, self.gated_hyps = _gated_keys(gated)


def _build_op(raw, ctx, prefix):
    """(EditOp, errors) from a draft op."""
    if not isinstance(raw, dict):
        return None, [f"{prefix}: op must be an object"]
    kind = raw.get("op")
    texts = []
    if kind == "RESTRUCTURE":
        if not ctx.allow_restructure:
            return None, [f"{prefix}: RESTRUCTURE is not allowed in this round"]
        extra = sorted(set(raw) - {"op", "lines"})
        lines = raw.get("lines")
        if extra or not (isinstance(lines, list) and lines and all(isinstance(x, str) and x.strip() for x in lines)):
            return None, [f"{prefix}: RESTRUCTURE carries only op and lines, a non-empty list of strings"]
        try:
            op = {"op": "RESTRUCTURE", "paragraphs": [S.text_to_paragraph(x, ctx.known) for x in lines]}
        except KeyError as e:
            return None, [f"{prefix}: {e.args[0]}"]
        texts = lines
    else:
        extra = sorted(set(raw) - {"op", "index", "text"})
        if extra:
            return None, [f"{prefix}: unknown op keys {extra}"]
        op = dict(raw)
        if isinstance(op.get("text"), str):
            texts = [op["text"]]
            if S.VAR_RE.search(op["text"]):
                try:
                    op["paragraphs"] = [S.text_to_paragraph(op.pop("text"), ctx.known)]
                except KeyError as e:
                    return None, [f"{prefix}: {e.args[0]}"]
    errs = [f"{prefix}: {e}" for e in contracts.errors("EditOp", op)]
    if errs:
        return None, errs
    n = len(ctx.paras)
    idx = op.get("index")
    if op["op"] in ("UPDATE", "REMOVE") and not idx < n:
        errs.append(f"{prefix}.index: {idx} is outside 0..{n - 1}")
    if op["op"] == "ADD" and "index" in op and idx > n:
        errs.append(f"{prefix}.index: ADD index {idx} is past the end ({n})")
    for t in texts:
        errs += [f"{prefix}: {e}" for e in injection_errors(t, ctx.windows)]
    return op, errs


def draft_errors(d, ctx, prefix="card"):
    """(Card or None, errors) for one draft."""
    if not isinstance(d, dict):
        return None, [f"{prefix}: a card is an object"]
    errs = []
    extra = sorted(set(d) - set(DRAFT_KEYS))
    missing = [k for k in DRAFT_KEYS if k not in d]
    if extra:
        errs.append(f"{prefix}: unknown keys {extra}; the controller fills card_id, share and archetypes")
    if missing:
        errs.append(f"{prefix}: missing {missing}")
    if errs:
        return None, errs
    mode = d["mode"] if isinstance(d["mode"], str) else None
    if mode not in ctx.modes:
        errs.append(f"{prefix}.mode: {mode!r} is not one of the modes given")
    if not (isinstance(d["cause"], str) and d["cause"].strip()):
        errs.append(f"{prefix}.cause: a non-empty hypothesis is required")
    else:
        errs += [f"{prefix}.cause: {e}" for e in X.cause_errors(d["cause"].strip())]
        sep = S.ONE_CAUSE.search(d["cause"])
        if sep:
            errs.append(f"{prefix}.cause: {sep.group(0)!r} reads as a second cause; write one cause with no comma, "
                        "semicolon, slash, plus, ampersand, bar or 'and'")
        ce = COUNTER_RE.search(d["cause"])
        rid = ce.group(1).rstrip(".") if ce else None
        if rid and rid.lower() != "none" and rid not in ctx.turns:
            errs.append(f"{prefix}.cause: counterexample {rid!r} is not among the calls given; name a req_id from "
                        "the windows or write 'Counterexample: none.'")
    pr = d["predict"]
    if not (isinstance(pr, dict) and set(pr) == {"repair", "lift_pp"}
            and all(isinstance(pr[k], (int, float)) and not isinstance(pr[k], bool) for k in pr)):
        errs.append(f"{prefix}.predict: expected {{repair, lift_pp}} numbers")
    elif not 0 <= pr["repair"] <= 1:
        errs.append(f"{prefix}.predict.repair: {pr['repair']} is outside 0..1")
    op, op_errs = _build_op(d["op"], ctx, f"{prefix}.op")
    errs += op_errs
    cited = d["cited"]
    if not (isinstance(cited, list) and cited):
        errs.append(f"{prefix}.cited: at least one citation is required")
        cited = []
    out_cited = []
    for k, c in enumerate(cited):
        p = f"{prefix}.cited[{k}]"
        if isinstance(c, dict) and sorted(set(c) - set(CITE_KEYS) - {"archetype"}):
            errs.append(f"{p}: unknown keys {sorted(set(c) - set(CITE_KEYS) - {'archetype'})}")
            continue
        ce = _cite_errors(c, ctx.turns, ctx.arch, p)
        if not ce and mode in ctx.modes and c["req_id"] not in ctx.modes[mode]["req_ids"]:
            ce.append(f"{p}: call {c['req_id']} is not in mode {mode}")
        errs += ce
        if not ce:
            out_cited.append({"req_id": c["req_id"], "i": c["i"], "quote": c["quote"],
                              "archetype": ctx.arch(c["req_id"]) or ""})
    if mode in ctx.modes and not errs:
        need = min(2, len(ctx.mode_windows.get(mode, ())))
        if len({c["req_id"] for c in out_cited}) < need:
            errs.append(f"{prefix}.cited: cite at least {need} calls of mode {mode}")
        if len(ctx.mode_archs.get(mode, ())) >= 2 and len({c["archetype"] for c in out_cited if c["archetype"]}) < 2:
            errs.append(f"{prefix}.cited: cite at least 2 archetypes; mode {mode} has "
                        f"{sorted(ctx.mode_archs[mode])}")
    if errs:
        return None, errs
    card = {"card_id": "card-" + contracts.canonical_hash({"parent": ctx.parent, "mode": mode, "op": op})[:12],
            "mode": mode, "share": ctx.share.get(mode, 0.0), "cause": d["cause"].strip(), "op": op,
            "cited": out_cited, "predict": {"repair": pr["repair"], "lift_pp": pr["lift_pp"]}}
    if mode in getattr(ctx, "losses", {}):
        card["losses"] = dict(ctx.losses[mode])
    ce = contracts.errors("Card", card)
    return (None, [f"{prefix}: {e}" for e in ce]) if ce else (card, [])


def screen(value, ctx, n, min_modes):
    """(cards kept in order, unique, at most n; per-card errors {index: [..]}; batch errors)."""
    if not (isinstance(value, dict) and set(value) == {"cards"} and isinstance(value["cards"], list)):
        return [], {}, ['the reply must be one object {"cards": [...]}']
    cards, bad, batch, seen = [], {}, [], set()
    drafts = value["cards"]
    if not drafts:
        batch.append("cards is empty")
    if len(drafts) > n:
        batch.append(f"{len(drafts)} cards; at most {n}")
    for k, d in enumerate(drafts):
        card, errs = draft_errors(d, ctx, f"cards[{k}]")
        if card is not None:
            key = contracts.canonical_hash(card["op"])
            hyp = (card["mode"], X.cause_id(card["cause"]))
            if key in seen:
                errs = [f"cards[{k}]: repeats the op of an earlier card"]
                card = None
            elif card["card_id"] in ctx.gated_ids or hyp in ctx.gated_hyps:
                errs = [f"cards[{k}]: {hyp[1]} on mode {hyp[0]} was already gated on this champion; "
                        "propose a different edit"]
                card = None
            seen.add(key)
        if card is None:
            bad[k] = errs
        elif len(cards) < n:
            cards.append(card)
    if len({c["mode"] for c in cards}) < min_modes:
        batch.append(f"the valid cards cover {len({c['mode'] for c in cards})} modes; spread them over at least "
                     f"{min_modes}")
    return cards, bad, batch


def _parse(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        pass
    if isinstance(text, str):
        i, j = text.find("{"), text.rfind("}")
        if 0 <= i < j:
            try:
                return json.loads(text[i:j + 1])
            except ValueError:
                return None
    return None


def propose(snapshot, modes, windows, digest, n=8, *, llm_fn=None, facts=None, allow_restructure=False,
            max_tokens=None, log=None, archetype_of=None, phase=None, gated=None):
    llm_fn = llm_fn or llm.complete
    log = log if log is not None else []
    contracts.validate("Snapshot", snapshot)
    phase = packer.phase_of(digest, phase)
    if gated is None and isinstance(digest, dict):
        gated = digest.get("gated")
    messages, tokens = packer.pack(snapshot, modes, windows, digest, n=n, facts=facts, phase=phase,
                                   allow_restructure=allow_restructure, max_tokens=max_tokens, log=log)
    kept = [e for e in log if e.get("event") == "packed"][-1]["windows"]  # pack drops windows from the end
    sent = [packer.clamp(w) for w in windows][:kept]
    ctx = _Ctx(snapshot, modes, sent, archetype_of, allow_restructure, gated)
    min_modes = packer.min_modes(modes, sent, n)

    def card_errors(value):
        _, bad, batch = screen(value, ctx, n, min_modes)
        return batch + [e for k in sorted(bad) for e in bad[k]]
    card_errors.__name__ = "card_errors"

    try:
        r = llm_fn(MODEL, S.propose_system(), messages, schema=card_errors, effort=EFFORT,
                   max_tokens=MAX_OUTPUT_TOKENS)
        value, usage, backend = r["json"], r["usage"], r["backend"]
    except contracts.SchemaError as e:
        value, usage, backend = _parse(e.text), None, None
        log.append({"event": "schema_miss", "step": "propose", "errors": e.errors[:10]})
    if value is None:
        log.append({"event": "no_cards", "step": "propose", "reason": "unparseable reply"})
        return []
    cards, bad, batch = screen(value, ctx, n, min_modes)
    for k in sorted(bad):
        log.append({"event": "card_dropped", "step": "propose", "index": k, "errors": bad[k][:5]})
    log.append({"event": "proposed", "step": "propose", "model": MODEL, "effort": EFFORT, "phase": phase,
                "cards": len(cards),
                "dropped": len(bad), "batch_errors": batch, "packed_tokens": tokens, "usage": usage,
                "backend": backend})
    return cards
