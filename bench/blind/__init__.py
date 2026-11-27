"""B14 blind world: two archetypes absent from our bank, Sonnet buyers, cap 8, built by a separate agent.

The worlds live in bench/blind/worlds.jsonl (one World per line, split BLIND). Nothing under coach/ may
import or read this package (tests/bench grep test); only bench/run.py B14 loads it.

load(path=None) -> list[World]   (validated, split BLIND)
check(worlds, bank_archetypes) -> list[str] problems (empty = fine)
stub_worlds() -> a synthetic BLIND set for --dry
"""
import json
import os

from coach import contracts

HERE = os.path.dirname(os.path.abspath(__file__))
WORLDS = os.path.join(HERE, "worlds.jsonl")
CAP, BUYER_MODEL = 8, "claude-sonnet-5-5"


def load(path=None):
    path = path or WORLDS
    with open(path, encoding="utf-8") as f:
        return [contracts.validate("World", json.loads(l)) for l in f if l.strip()]


def check(worlds, bank_archetypes):
    errs = []
    archs = {w["archetype"] for w in worlds}
    if len(archs) != 2:
        errs.append(f"expected 2 archetypes, got {sorted(archs)}")
    for a in sorted(archs & set(bank_archetypes)):
        errs.append(f"archetype {a!r} is in the bank")
    for w in worlds:
        if w["split"] != "BLIND":
            errs.append(f"{w['world_id']}: split {w['split']}")
        errs += [f"{w['world_id']}: {e}" for e in contracts.errors("World", w)]
    return errs


def stub_worlds(n_per_arch=4):
    out = []
    for a in ("stub-blind-ghoster", "stub-blind-committee"):
        for i in range(n_per_arch):
            w = contracts.example("World")
            w.update(world_id=f"{a}-{i:02d}", split="BLIND", archetype=a, domain="freight_carrier",
                     persona=f"{a} buyer {i}", opening="Who is this?", expect="close")
            w["hidden"] = {"reservation": 2100 + 10 * i, "walk_turn": 7, "objections": ["price"]}
            w["hash"] = contracts.canonical_hash({k: v for k, v in w.items() if k != "hash"})
            out.append(w)
    return out
