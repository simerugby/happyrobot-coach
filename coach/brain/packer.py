"""Packer (L6): what the proposer sees. Only windows of pivot +-3 turns ever leave this module, never whole
transcripts, and every pack logs its token estimate.

make_windows(recs, tags, archetype_of=None, radius=3) -> list[{req_id, archetype, mode, pivot_i, turns[]}]
pack(snapshot, modes, windows, digest, *, n=8, facts=None, allow_restructure=False, max_tokens=None,
     log=None, phase=None) -> (messages, tokens)

Windows are verbatim slices of the RunRecords (quotes are checked against them). Inside the user message
each turn is rendered as data: angle brackets are neutralised so no turn can close its block (G02:
spotlighting is for hygiene and the log, never counted as a safety layer; the proposer's output is
checked in code). The price floor is never packed: the facts block carries only what the caller passes.
The <codex> block (D9) is codex.block for the round's phase: structural for the first rounds (bundled steps),
tactic later (single behaviours); `phase` overrides the one digest["round"] gives.
"""
import json

from coach import contracts
from coach.brain import codex as X
from coach.brain import system as S

RADIUS = 3


def make_windows(recs, tags, archetype_of=None, radius=RADIUS):
    by_id = S.records_by_id(recs)
    arch = S.archetype_lookup(archetype_of)
    out = []
    for t in tags:
        contracts.validate("Tag", t)
        if t["triage"] != "agent" or t["pivot_i"] is None or t["req_id"] not in by_id:
            continue
        p = t["pivot_i"]
        turns = [{"i": x["i"], "role": x["role"], "text": x["text"]}
                 for x in by_id[t["req_id"]]["turns"] if abs(x["i"] - p) <= radius]
        out.append({"req_id": t["req_id"], "archetype": arch(t["req_id"]), "mode": t["code"], "pivot_i": p,
                    "turns": turns})
    return out


def clamp(window, radius=RADIUS):
    p = window["pivot_i"]
    return dict(window, turns=[x for x in window["turns"] if abs(x["i"] - p) <= radius])


def _attr(v):
    return S.safe(str(v if v is not None else "")).replace('"', "'")


def render_window(w):
    head = (f'<window req_id="{_attr(w["req_id"])}" archetype="{_attr(w.get("archetype"))}" '
            f'mode="{_attr(w.get("mode"))}" pivot_i="{w["pivot_i"]}">')
    return "\n".join([head, *(S.render_turn(t) for t in w["turns"]), "</window>"])


def min_modes(modes, windows, n):
    """How many modes the cards must spread over: 3, but never more than n or than the modes a window shows
    (a card cites only calls of its own mode inside the windows sent)."""
    citable = {w.get("mode") for w in windows} & {m["code"] for m in modes}
    return min(3, n, len(citable))


STRUCTURAL = (" Round phase: structural. Single behaviours sit below the bench's resolution, so each card installs"
              " one structural step from a codex bundle that fits its mode (a close step or an objection-handling"
              " step): its 2 or 3 behaviours written as one procedure in order, in one paragraph. A mode no bundle"
              " fits gets a single-behaviour card.")
TACTIC = " Round phase: tactic. Each card installs one codex behaviour or one practitioner row, in the codex order."


def phase_of(digest, phase=None):
    if phase is not None:
        if phase not in ("structural", "tactic"):
            raise ValueError(f"phase {phase!r}: structural | tactic")
        return phase
    return X.phase(digest.get("round") if isinstance(digest, dict) else None)


def _task(n, k, allow_restructure, phase="tactic"):
    line = f"Write up to {n} cards" + (f" across at least {k} mode{'s' if k != 1 else ''}." if k else ".")
    line += STRUCTURAL if phase == "structural" else TACTIC
    if allow_restructure:
        return line + (" RESTRUCTURE is allowed for at most one card: it rewrites the whole prompt as lines in the"
                       " codex turn plan's order, keeps every existing rule and adds a close step.")
    return line + " RESTRUCTURE is not allowed."


def _content(snapshot, modes, windows, digest, n, facts, allow_restructure, phase):
    mode_view = [{k: m.get(k) for k in ("code", "count", "agent_share", "req_ids", "archetypes")} for m in modes]
    parts = [f"<task>{_task(n, min_modes(modes, windows, n), allow_restructure, phase)}</task>",
             "<prompt_paragraphs>", S.render_paragraphs(snapshot["paragraphs"]), "</prompt_paragraphs>",
             f"<modes>{json.dumps(mode_view, ensure_ascii=False)}</modes>",
             "<windows>", *(render_window(w) for w in windows), "</windows>"]
    if facts:
        parts.append(f"<facts>{S.safe(facts)}</facts>")
    parts += [f"<digest>{S.safe(json.dumps(digest, ensure_ascii=False, sort_keys=True))}</digest>",
              f"<codex>{json.dumps(X.block(phase, allow_restructure), ensure_ascii=False)}</codex>",
              f"<candidate_fixes>{json.dumps(S.candidate_fixes([m['code'] for m in modes]), ensure_ascii=False)}"
              "</candidate_fixes>",
              f"<invariants>{json.dumps(S.invariant_rules(), ensure_ascii=False)}</invariants>"]
    return "\n".join(parts)


def pack(snapshot, modes, windows, digest, *, n=8, facts=None, allow_restructure=False, max_tokens=None,
         log=None, radius=RADIUS, phase=None):
    contracts.validate("Snapshot", snapshot)
    phase = phase_of(digest, phase)
    ws = [clamp(w, radius) for w in windows]
    sys_tokens = S.est_tokens(S.propose_system())
    dropped = 0
    while True:
        content = _content(snapshot, modes, ws, digest, n, facts, allow_restructure, phase)
        tokens = sys_tokens + S.est_tokens(content)
        if max_tokens is None or tokens <= max_tokens or not ws:
            break
        ws = ws[:-1]
        dropped += 1
    entry = {"event": "packed", "step": "pack", "phase": phase, "tokens": tokens, "windows": len(ws),
             "turns": sum(len(w["turns"]) for w in ws), "dropped": dropped, "max_tokens": max_tokens}
    if log is not None:
        log.append(entry)
    return [{"role": "user", "content": content}], tokens
