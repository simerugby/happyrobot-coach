"""Tagger (L6): one Haiku call per lost call -> one Tag, run in parallel.

tag(recs, taxonomy, *, llm_fn=None, policy=None, workers=8, log=None) -> list[Tag]

The model is a quarantined reader: it returns the Tag fields except req_id, which the controller adds.
Every reply is checked in code (shape, known code and stage, pivot on an agent turn, quote verbatim in
the cited turn); llm.complete retries a miss once with the errors appended. A call that misses twice is
filed UNREADABLE in the log and yields no Tag (G02 conclusion 5), so every returned Tag is valid.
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


def tag_errors(obj, rec, known_codes):
    """Every problem with one tagger reply for rec; [] when it makes a valid Tag."""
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
    return errs


def _validator(rec, known_codes):
    def check(value):
        return tag_errors(value, rec, known_codes)
    check.__name__ = "tag_errors"
    return check


def _one(rec, system, known_codes, llm_fn, policy):
    r = llm_fn(MODEL, system, [{"role": "user", "content": render_call(rec, policy)}],
               schema=_validator(rec, known_codes), effort=EFFORT, max_tokens=MAX_TOKENS)
    obj = r["json"]
    return contracts.validate("Tag", {"req_id": rec["req_id"], **{k: obj[k] for k in FIELDS}}), r


def tag(recs, taxonomy, *, llm_fn=None, policy=None, workers=8, log=None):
    llm_fn = llm_fn or llm.complete
    log = log if log is not None else []
    taxonomy = S.merged_taxonomy(taxonomy)
    known = set(S.taxonomy_codes(taxonomy)) | set(S.SPECIAL_CODES)
    system = S.tag_system(taxonomy)
    todo = []
    for rec in recs:
        contracts.validate("RunRecord", rec)
        if rec["status"] != "ok" or not rec["turns"]:
            log.append({"event": "skipped", "step": "tag", "req_id": rec["req_id"], "status": rec["status"]})
        else:
            todo.append(rec)
    results = [None] * len(todo)
    if todo:
        with cf.ThreadPoolExecutor(max_workers=max(1, min(workers, len(todo)))) as ex:
            futs = {ex.submit(_one, rec, system, known, llm_fn, policy): k for k, rec in enumerate(todo)}
            for f in cf.as_completed(futs):
                k = futs[f]
                rid = todo[k]["req_id"]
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
