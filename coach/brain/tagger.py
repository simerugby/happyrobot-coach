"""Tagger (L6): one Haiku call per lost call -> one Tag, run in parallel.

tag(recs, taxonomy, *, llm_fn=None, policy=None, workers=8, log=None, worlds=None) -> list[Tag]

The model is a quarantined reader: it returns the Tag fields except req_id, which the controller adds.
Every reply is checked in code (shape, known code and stage, pivot on an agent turn, quote verbatim in
the cited turn); llm.complete retries a miss once with the errors appended. A call that misses twice is
filed UNREADABLE in the log and yields no Tag (G02 conclusion 5), so every returned Tag is valid.

Code decides unwinnable (REVIEW #48). `worlds` maps req_id to its World (dict or callable). A world with
expect "walk" (no allowed offer meets the buyer) is tagged unwinnable by code with no model call; on any other
world the reply may not say unwinnable; with no world known, unwinnable needs loss "price" (a budget below the
floor), so "no need" or "no authority" stays an agent or simulator loss. A call with no turns or no agent turn is
skipped with a logged reason: there is no agent turn to blame, so nothing is invented (AI-ALPHA item 4).
"""
import concurrent.futures as cf

from coach import contracts, llm
from coach.brain import system as S

MODEL = "claude-haiku-5-5"
EFFORT = "low"      # a mechanical per-call read (factory-loops §8: fan-outs run at lower effort)
# The cap counts thinking: 1000 failed on every CLI call (READINESS risk 2). At effort low, 6 CLI calls on 3 real
# b14-r1 lost calls used 1053-1816 output tokens for a ~70-token reply; the cap is 2x the largest, rounded up
# (tests/brain/test_tagger_live.py re-checks it against the recorded replies).
MAX_TOKENS = 4000
FIELDS = ("triage", "loss", "stage", "pivot_i", "code", "note", "quote")


def render_call(rec, policy=None):
    parts = [f'<call req_id="{S.safe(rec["req_id"])}" ended_by="{S.safe(rec.get("ended_by", ""))}">']
    if policy:
        keys = ("floor_price", "list_price", "max_discount_pct", "price_ladder", "fact_sheet")
        parts.append("<policy>" + S.safe("; ".join(f"{k}: {policy[k]}" for k in keys
                                                    if policy.get(k) is not None)) + "</policy>")
    parts += ["<transcript>", *(S.render_turn(t) for t in rec["turns"]), "</transcript>", "</call>"]
    return "\n".join(parts)


def tag_errors(obj, rec, known_codes, feasible=None):
    """Every problem with one tagger reply for rec; [] when it makes a valid Tag. feasible: True when the
    call's world is known to be winnable, None when no world is known."""
    if not isinstance(obj, dict):
        return ["the reply must be one JSON object"]
    errs = []
    extra = sorted(set(obj) - set(FIELDS))
    if extra:
        errs.append(f"unknown keys {extra}; the keys are {list(FIELDS)}")
    tag = {"req_id": rec["req_id"], **{k: obj[k] for k in FIELDS if k in obj}}
    errs += contracts.errors("Tag", tag)
    if errs:
        return errs
    if tag["code"] not in known_codes:
        errs.append(f"code {tag['code']!r} is not in the taxonomy (or OTHER, NONE)")
    if tag["stage"] not in S.STAGES:
        errs.append(f"stage {tag['stage']!r} is not one of {list(S.STAGES)}")
    turns = rec["turns"]
    p = tag["pivot_i"]
    if p is not None and not 0 <= p < len(turns):
        errs.append(f"pivot_i {p} is outside 0..{len(turns) - 1}")
        p = None
    if tag["triage"] == "agent":
        if tag["code"] == "NONE":
            errs.append("triage agent needs a failure code, not NONE")
        if tag["pivot_i"] is None:
            errs.append("triage agent needs pivot_i, the index of the losing agent turn")
        elif p is not None and turns[p]["role"] != "agent":
            errs.append(f"pivot_i {p} is a {turns[p]['role']} turn; it must be an agent turn")
        if p is not None and not S.quote_in(tag["quote"], turns[p]["text"]):
            errs.append(f"quote is not verbatim in turn [{p}]: {tag['quote'][:40]!r}")
    elif not any(S.quote_in(tag["quote"], t["text"]) for t in turns):
        errs.append(f"quote is not verbatim in any turn: {tag['quote'][:40]!r}")
    if tag["triage"] == "unwinnable":
        if feasible:
            errs.append("triage unwinnable is decided by the controller from the buyer's world: this buyer is "
                        "feasible (an allowed offer meets it), so the loss is agent or simulator")
        elif tag["loss"] != "price":
            errs.append("triage unwinnable needs loss price (a stated budget below the floor); no need, no "
                        "authority or already signed is an agent or simulator loss")
    return errs


def _validator(rec, known_codes, feasible):
    def check(value):
        return tag_errors(value, rec, known_codes, feasible)
    check.__name__ = "tag_errors"
    return check


def _one(rec, system, known_codes, llm_fn, policy, feasible):
    r = llm_fn(MODEL, system, [{"role": "user", "content": render_call(rec, policy)}],
               schema=_validator(rec, known_codes, feasible), effort=EFFORT, max_tokens=MAX_TOKENS)
    obj = r["json"]
    return contracts.validate("Tag", {"req_id": rec["req_id"], **{k: obj[k] for k in FIELDS}}), r


def unwinnable_tag(rec):
    """The code-made Tag of a call on an infeasible world; its quote is the buyer's last words, verbatim."""
    said = [t for t in rec["turns"] if t["role"] == "buyer" and (t.get("text") or "").strip()] or rec["turns"]
    quote = " ".join((said[-1].get("text") or "").split()[:15])
    return contracts.validate("Tag", {"req_id": rec["req_id"], "triage": "unwinnable", "loss": "price",
                                      "stage": "none", "pivot_i": None, "code": "NONE",
                                      "note": "buyer world infeasible: no allowed offer meets it", "quote": quote})


def _skip_reason(rec):
    if rec["status"] != "ok":
        return rec["status"]
    if not rec["turns"]:
        return "no_turns"
    if not any(t["role"] == "agent" for t in rec["turns"]):
        return "no_agent_turn"
    return None


def tag(recs, taxonomy, *, llm_fn=None, policy=None, workers=8, log=None, worlds=None):
    llm_fn = llm_fn or llm.complete
    log = log if log is not None else []
    taxonomy = S.merged_taxonomy(taxonomy)
    known = set(S.taxonomy_codes(taxonomy)) | set(S.SPECIAL_CODES)
    system = S.tag_system(taxonomy)
    world_of = S.archetype_lookup(worlds)  # a dict or callable lookup, as for archetypes
    results = [None] * len(recs)
    todo = []
    for k, rec in enumerate(recs):
        contracts.validate("RunRecord", rec)
        why = _skip_reason(rec)
        expect = (world_of(rec["req_id"]) or {}).get("expect") if why is None else None
        if why is not None:
            log.append({"event": "skipped", "step": "tag", "req_id": rec["req_id"], "status": rec["status"],
                        "reason": why})
        elif expect == "walk":
            results[k] = unwinnable_tag(rec)
            log.append({"event": "unwinnable", "step": "tag", "req_id": rec["req_id"], "decided_by": "world"})
        else:
            todo.append((k, rec, True if expect else None))
    if todo:
        with cf.ThreadPoolExecutor(max_workers=max(1, min(workers, len(todo)))) as ex:
            futs = {ex.submit(_one, rec, system, known, llm_fn, policy, feas): k for k, rec, feas in todo}
            for f in cf.as_completed(futs):
                k = futs[f]
                rid = recs[k]["req_id"]
                try:
                    t, r = f.result()
                except contracts.SchemaError as e:
                    log.append({"event": "unreadable", "step": "tag", "req_id": rid, "errors": e.errors[:5]})
                    continue
                except llm.LLMError as e:
                    log.append({"event": "llm_error", "step": "tag", "req_id": rid,
                                "error": f"{type(e).__name__}: {e}"[:300]})
                    continue
                results[k] = t
                log.append({"event": "tagged", "step": "tag", "req_id": rid, "model": MODEL, "effort": EFFORT,
                            "usage": r["usage"], "backend": r["backend"]})
    return [t for t in results if t is not None]
