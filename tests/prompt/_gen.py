"""Seeded generator of Plate Paragraph[] with variable chips, for the L2 tests (not a test module)."""
import json
import os
import random

from coach.stubs import md_to_paragraphs

WORDS = ("ask the buyer one question at a time and wait for the answer before you quote "
         "confirm price lanes start date pickup window plan term email follow up close").split()
HEADINGS = ["# Identity", "# Objective", "# Instructions", "# Rules", "# Guardrails", "# Context"]
VARS = [("inputs", "company_name"), ("inputs", "contact_name"), ("context", "lane"), ("system", "today"),
        ("inputs", "load.origin")]  # dotted var ids are legal (fake_hr VAR_RE)


def _leaf(rng):
    leaf = {"text": " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 6))) + " "}
    if rng.random() < 0.2:
        leaf["bold"] = True
    return leaf


def _chip(rng):
    g, v = rng.choice(VARS)
    chip = {"type": "variable", "children": [{"text": ""}], "group_id": g, "variable_id": v}
    if rng.random() < 0.3:
        chip["id"] = f"chip-{rng.randint(0, 9999)}"  # extra Plate attributes must survive verbatim
    return chip


def paragraphs(seed):
    rng = random.Random(seed)
    out = []
    for _ in range(rng.randint(3, 14)):
        r = rng.random()
        if r < 0.15:
            out.append({"type": "paragraph", "children": [{"text": rng.choice(HEADINGS)}]})
        elif r < 0.22:
            out.append({"type": "paragraph", "children": [{"text": ""}]})
        else:
            kids = [(_chip(rng) if rng.random() < 0.35 else _leaf(rng)) for _ in range(rng.randint(1, 5))]
            par = {"type": "paragraph", "children": kids}
            if rng.random() < 0.2:
                par["id"] = f"p-{rng.randint(0, 9999)}"
            out.append(par)
    return out


def corpus(n=200):
    return [paragraphs(s) for s in range(n)]


BASE_MD = ("# Identity\n"
           "You are Sam from Lanewise Logistics calling {{inputs.company_name}}.\n"
           "This call may be recorded for quality purposes.\n"
           "If asked, say plainly that you are an AI assistant.\n"
           "\n"
           "# Instructions\n"
           "1. Introduce yourself and give one reason for the call.\n"
           "2. Ask about their current trucking and what goes wrong with it.\n"
           "3. Quote the standard plan at 2400 per month.\n"
           "4. Answer objections briefly.\n"
           "\n"
           "# Guardrails\n"
           "Never offer less than 1950 per month.\n"
           "Never promise terms that are not in the fact sheet.\n")


def base():
    return md_to_paragraphs(BASE_MD.rstrip("\n"))


def policy():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "..", "..", "assets", "playbook", "policy.example.json"), encoding="utf-8") as f:
        return json.load(f)


def train_texts():
    """Every string in the TRAIN buyer records of all three domains (what leakage is scanned against)."""
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "assets", "buyers", "populations")
    out = []
    for dom in sorted(os.listdir(root)):
        p = os.path.join(root, dom, "train.jsonl")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                out += [json.loads(line) for line in f if line.strip()]
    return out


def record(req_id, turns):
    return {"req_id": req_id, "status": "ok", "ended_by": "buyer_walk", "t0": "2026-11-28T10:00:00Z",
            "t1": "2026-11-28T10:01:00Z",
            "turns": [{"i": i, "role": r, "text": t, "tool_calls": []} for i, (r, t) in enumerate(turns)]}


RECORDS = [
    record("r-prober-1", [("agent", "Our standard plan is twenty four hundred a month."),
                          ("buyer", "That sounds fine. How would we get started?"),
                          ("agent", "Feel free to reach out whenever you have questions.")]),
    record("r-skeptic-2", [("agent", "We guarantee a two-hour pickup window."),
                           ("buyer", "Okay, so what's the next step?"),
                           ("agent", "Let me know what you think and we can talk again.")]),
]


def card(op, cause="CLOSE_NO_ASK", mode="close", cited=None):
    cited = cited if cited is not None else [
        {"req_id": "r-prober-1", "i": 2, "quote": "Feel free to reach out whenever you have questions.",
         "archetype": "prober"},
        {"req_id": "r-skeptic-2", "i": 2, "quote": "Let me know what you think", "archetype": "skeptic"}]
    return {"card_id": "c-test", "mode": mode, "share": 0.4, "cause": cause, "op": op, "cited": cited,
            "predict": {"repair": 0.5, "lift_pp": 10.0}}
