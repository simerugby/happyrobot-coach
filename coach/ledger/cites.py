"""Cited quotes resolved against the stored transcripts (`runs/transcripts/<req_id>.json`, one RunRecord each).

A cite resolves when its run's transcript exists, holds turn `i`, and that turn's text contains the quote
byte for byte; the turn's role (agent or buyer) is the speaker. Statuses: ok, no_transcript, bad_transcript,
no_turn, not_verbatim. Nothing is fuzzy-matched: a quote that is close is still not_verbatim.
"""
import json
import os
import pathlib
import urllib.parse

from coach import contracts as C

_SAFE = "-_.~@+=,"  # the loop's name rule (coach/loop/transcripts.py SAFE): every other char, ':' and '%' included, is %-escaped


def transcripts_dir(ledger_path):
    """runs/ledger.jsonl -> runs/transcripts/ (CONTRACT layout)."""
    return pathlib.Path(ledger_path).resolve().parent / "transcripts"


def transcript_path(tdir, req_id):
    """The file for one run: the req id percent-encoded (':' in twin ids is not a Windows file name char),
    the same name the loop writes, so every cite resolves to the file the loop stored."""
    return pathlib.Path(tdir) / (urllib.parse.quote(str(req_id), safe=_SAFE) + ".json")


def save(rec, tdir):
    """Write one RunRecord to its transcript file (atomic replace) and return the path. The loop calls
    this for every finished run, so every cite a card makes can be resolved later."""
    C.validate("RunRecord", rec)
    tdir = pathlib.Path(tdir)
    tdir.mkdir(parents=True, exist_ok=True)
    p = transcript_path(tdir, rec["req_id"])
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, sort_keys=True), encoding="utf-8", newline="\n")
    os.replace(tmp, p)
    return p


def _load(tdir, req_id, cache):
    if req_id not in cache:
        p = transcript_path(tdir, req_id)
        if not p.is_file():
            cache[req_id] = "no_transcript"
        else:
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
                turns = rec["turns"] if isinstance(rec, dict) and rec.get("req_id") == req_id else None
                cache[req_id] = {t["i"]: t for t in turns if isinstance(t, dict)} if isinstance(turns, list) \
                    else "bad_transcript"
            except (OSError, ValueError, KeyError, TypeError):
                cache[req_id] = "bad_transcript"
    return cache[req_id]


def resolve(recs, tdir):
    """One row per cited quote, in ledger order:
    {seq, candidate_id, req_id, i, quote, archetype, role, status}."""
    out, cache = [], {}
    for r in recs:
        for q in (r.get("card") or {}).get("cited", []):
            turns = _load(tdir, q["req_id"], cache)
            role, status = None, turns if isinstance(turns, str) else None
            if status is None:
                t = turns.get(q["i"])
                if t is None:
                    status = "no_turn"
                else:
                    role = t.get("role") if t.get("role") in C.ROLES else None
                    status = "ok" if role and isinstance(t.get("text"), str) and q["quote"] in t["text"] \
                        else "not_verbatim"
            out.append({"seq": r["seq"], "candidate_id": r.get("candidate_id"), "req_id": q["req_id"],
                        "i": q["i"], "quote": q["quote"], "archetype": q.get("archetype"), "role": role,
                        "status": status})
    return out


def summary(rows):
    return {"cited": len(rows), "resolved": sum(r["status"] == "ok" for r in rows)}
