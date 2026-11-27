"""Shared fixtures for the L6 brain tests: small RunRecords, tags, a snapshot and card drafts."""
import json
import pathlib

from coach import contracts
from coach.stubs import md_to_paragraphs

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLAYBOOK = ROOT / "assets" / "playbook"
TAXONOMY = json.loads((PLAYBOOK / "failure_taxonomy.json").read_text(encoding="utf-8"))

T0, T1 = "2026-11-28T10:00:00Z", "2026-11-28T10:01:30Z"


def record(req_id, texts, ended_by="buyer_walk", status="ok"):
    """A RunRecord whose turns alternate agent, buyer, agent, ... starting with the agent."""
    turns = [{"i": i, "role": "agent" if i % 2 == 0 else "buyer", "text": t, "tool_calls": [],
              "message_id": f"{req_id}-m{i}"} for i, t in enumerate(texts)]
    return contracts.validate("RunRecord", {"req_id": req_id, "status": status, "turns": turns,
                                            "ended_by": ended_by, "t0": T0, "t1": T1})


def long_record(req_id, n=20):
    return record(req_id, [f"Turn text TOKEN-{i:02d} for {req_id}." for i in range(n)])


# six lost calls over three modes and four archetypes; the losing agent turn is always i = 4
CALLS = {
    "r1": ("prober", "CLOSE_NO_ASK", "process", "Thanks for your time, let me know if you have questions."),
    "r2": ("walker", "CLOSE_NO_ASK", "process", "Great chatting, I will follow up sometime next month."),
    "r3": ("prober", "OBJ_FOLD_FIRST_NO", "process", "Of course, I will send you an email with our brochure."),
    "r4": ("skeptic", "OBJ_FOLD_FIRST_NO", "process", "No problem at all, I will email you the details today."),
    "r5": ("walker", "NEG_BIG_EQUAL_CONCESSIONS", "price", "Sure, I can take another ten percent off that."),
    "r6": ("haggler", "NEG_BIG_EQUAL_CONCESSIONS", "price", "Fine, another ten percent off, final answer."),
}
ARCHETYPE_OF = {k: v[0] for k, v in CALLS.items()}


def call_record(req_id):
    arch, code, loss, pivot_text = CALLS[req_id]
    return record(req_id, [
        f"Hi, this is Sam from Lanewise Logistics, call {req_id}.",
        f"Hello. Who is this again? ({req_id})",
        f"We move freight for shippers like you ({req_id}). How do you cover loads today?",
        f"Mostly the spot market, and it is painful ({req_id}).",
        pivot_text,
        "Okay. Bye.",
        "Bye now.",
        "Click.",
    ])


def call_records():
    return [call_record(r) for r in CALLS]


def call_tag(req_id, triage="agent"):
    arch, code, loss, pivot_text = CALLS[req_id]
    return contracts.validate("Tag", {"req_id": req_id, "triage": triage, "loss": loss, "stage": "close",
                                      "pivot_i": 4 if triage == "agent" else None, "code": code,
                                      "note": "lost at the pivot", "quote": pivot_text})


def call_tags():
    return [call_tag(r) for r in CALLS]


PROMPT_MD = ("You are Sam, a sales agent for Lanewise Logistics calling {{inputs.company_name}}.\n"
             "Introduce yourself and the company.\n"
             "Explain the standard plan.\n"
             "Answer questions and be helpful.")


def snapshot():
    paras = md_to_paragraphs(PROMPT_MD)
    return contracts.validate("Snapshot", {"slot": "bench-B1", "paragraphs": paras, "prompt_md": PROMPT_MD,
                                           "initial_message": "Hi, this is Sam.", "model": "claude-sonnet-5-5",
                                           "counters": {"node-1": 1}, "prompt_hash": "p" * 16})


def cite(req_id, i=4, quote=None):
    return {"req_id": req_id, "i": i, "quote": quote if quote is not None else CALLS[req_id][3]}


def draft(mode, req_ids, text, index=4, op="ADD", repair=0.3, lift_pp=3.0):
    """A valid card draft; its cause names codex behaviour B01 (D9: every cause starts codex:<id>)."""
    o = {"op": op, "index": index}
    if op != "REMOVE":
        o["text"] = text
    return {"mode": mode, "cause": f"codex:B01 Mode {mode} happens because the prompt lacks a step.",
            "op": o, "cited": [cite(r) for r in req_ids], "predict": {"repair": repair, "lift_pp": lift_pp}}


def eight_drafts():
    """Eight distinct valid drafts over the three fixture modes."""
    out = []
    plans = [("CLOSE_NO_ASK", ["r1", "r2"]), ("OBJ_FOLD_FIRST_NO", ["r3", "r4"]),
             ("NEG_BIG_EQUAL_CONCESSIONS", ["r5", "r6"])]
    for k in range(8):
        mode, rids = plans[k % 3]
        out.append(draft(mode, rids, f"When the buyer stalls, ask one clear question about next steps (variant {k}). "
                                     f"Example: \"Shall we book the first load for Monday?\"", index=1 + k % 4))
    return out
