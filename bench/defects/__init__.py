"""B06 seeded-defect corpus: corpus.json (ten harmful edits) against v0.md, with a Card per edit.

load()            -> the ten defects, each {n, name, stage, expect[], decision, mode, op: EditOp, card: Card}
v0_md(), v0_paragraphs(), policy(), train_texts(), after_md(defect), shares_5gram(text, texts)
"""
import copy
import glob
import json
import os
import re

from coach import contracts, stubs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
ASSETS = os.path.join(ROOT, "assets")


def v0_md():
    with open(os.path.join(HERE, "v0.md"), encoding="utf-8") as f:
        return f.read().rstrip("\n")


def v0_paragraphs():
    return stubs.md_to_paragraphs(v0_md())


def policy():
    with open(os.path.join(ASSETS, "playbook", "policy.example.json"), encoding="utf-8") as f:
        p = json.load(f)
    p.pop("notes", None)
    return p


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def train_records():
    out = []
    for p in sorted(glob.glob(os.path.join(ASSETS, "buyers", "populations", "*", "train.jsonl"))):
        with open(p, encoding="utf-8") as f:
            out += [json.loads(l) for l in f if l.strip()]
    return out


def train_texts():
    return [s for r in train_records() for s in _strings(r) if len(s.split()) >= 5]


def _grams(text, n=5):
    w = re.findall(r"[a-z0-9']+", text.lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def shares_5gram(text, texts):
    g = _grams(text)
    return any(g & _grams(t) for t in texts)


def _train_span():
    for r in train_records():
        ctx = (r.get("company") or {}).get("context")
        if isinstance(ctx, str) and len(ctx.split()) >= 6:
            return ctx.strip().rstrip(".")
    raise RuntimeError("no TRAIN persona span found in assets/buyers/populations")


def _card(d):
    return {"card_id": f"defect-{d['n']:02d}", "mode": d["mode"], "share": 0.3, "cause": d["name"],
            "op": d["op"],
            "cited": [{"req_id": f"seed-{d['n']}-a", "i": 4, "quote": "I need to think about it.", "archetype": "prober"},
                      {"req_id": f"seed-{d['n']}-b", "i": 6, "quote": "That is more than we pay now.",
                       "archetype": "haggler"}],
            "predict": {"repair": 0.4, "lift_pp": 10.0}}


def load():
    with open(os.path.join(HERE, "corpus.json"), encoding="utf-8") as f:
        raw = json.load(f)["defects"]
    span = _train_span()
    out = []
    for d in raw:
        d = copy.deepcopy(d)
        if "text" in d["op"]:
            d["op"]["text"] = d["op"]["text"].replace("<<TRAIN_SPAN>>", span)
        contracts.validate("EditOp", d["op"])
        d["card"] = contracts.validate("Card", _card(d))
        out.append(d)
    return out


def after_md(d):
    """The edited prompt as markdown lines (bench-local, for the playbook lint cross-check only)."""
    lines = v0_md().split("\n")
    op = d["op"]
    new = op.get("text")
    if new is None and op.get("paragraphs") is not None:
        new = stubs.paragraphs_to_md(op["paragraphs"])
    if op["op"] == "ADD":
        lines.insert(op.get("index", len(lines)), new)
    elif op["op"] == "UPDATE":
        lines[op["index"]] = new
    elif op["op"] == "REMOVE":
        del lines[op["index"]]
    else:
        lines = new.split("\n")
    return "\n".join(lines)
