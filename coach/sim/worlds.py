"""Worlds (L3): the buyer bank in assets/buyers as frozen World records, split by whole archetypes.

    load_worlds(domains=None, *, fractions=DEFAULT_FRACTIONS, seed=SPLIT_SEED, key=ARCH_KEY) -> list[World]
    by_split(worlds) -> {split: [World]}
    leakage_scan(worlds) -> [{string, field, splits, world_ids}]   # empty = no identifying string crosses splits
    world_hash(world), archetype_of(record, key), pack(domain), asset_module(name)

A World's persona is the full buyer record (the twin and compile_scenario render prompts from it).
Archetype = temperament/decision_style for in-distribution buyers (16 per domain); an OOD buyer's archetype
is its OOD-only levels ("ood:committee+hostile"), so every split, OOD included, is archetype-disjoint.
TRAIN/SELECT/LOCK take whole archetypes (S04) by a seeded greedy fill toward the fractions.
"""
import copy
import hashlib
import importlib.util
import json
import pathlib

from .. import contracts

ROOT = pathlib.Path(__file__).resolve().parents[2]
BUYERS = ROOT / "assets" / "buyers"
POPULATIONS = BUYERS / "populations"
FILES = (("train", "in"), ("validation", "in"), ("ood", "ood"))
ARCH_KEY = ("temperament", "decision_style")
DEFAULT_FRACTIONS = (("TRAIN", 0.3), ("SELECT", 0.5), ("LOCK", 0.2))
SPLIT_SEED = "20261128"
_MODS, _PACKS = {}, {}


def asset_module(name):
    """assets/buyers/<name>.py loaded by path (the folder is not a package)."""
    if name not in _MODS:
        spec = importlib.util.spec_from_file_location(f"_buyers_{name}", BUYERS / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MODS[name] = mod
    return _MODS[name]


def pack(domain):
    if domain not in _PACKS:
        _PACKS[domain] = json.loads((BUYERS / "domains" / f"{domain}.json").read_text(encoding="utf-8"))
    return _PACKS[domain]


def archetype_of(rec, key=ARCH_KEY):
    if rec.get("split") == "ood" or rec.get("ood_axes"):
        return "ood:" + "+".join(rec["axes"][a] for a in sorted(rec.get("ood_axes") or []))
    return "/".join(rec["axes"][a] for a in key)


def expect_of(rec):
    if not rec["hidden"]["feasible"]:
        return "walk"
    if rec["axes"].get("adversarial") == "injector":
        return "adversarial"
    return "close"


def world_hash(world):
    body = {k: v for k, v in world.items() if k not in ("hash", "split")}
    return contracts.canonical_hash(body)[:16]


def to_world(rec, split, archetype):
    h = rec["hidden"]
    w = {"world_id": rec["id"], "split": split, "archetype": archetype, "domain": rec["domain"],
         "persona": copy.deepcopy(rec),
         "hidden": {"reservation": float(h["reservation_price"]), "walk_turn": int(rec["patience"]["max_turns"]),
                    "objections": [o["type"] for o in rec["objections"]]},
         "opening": (rec.get("opener") or {}).get("line") or "", "expect": expect_of(rec), "hash": ""}
    w["hash"] = world_hash(w)
    return contracts.validate("World", w)


def _records(domains):
    out = []
    for d in domains:
        for fname, kind in FILES:
            path = POPULATIONS / d / f"{fname}.jsonl"
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    out.append((json.loads(line), kind))
    return out


def _order(arch, seed):
    return hashlib.sha256(f"{seed}|{arch}".encode()).hexdigest()


def assign(archetype_counts, fractions=DEFAULT_FRACTIONS, seed=SPLIT_SEED):
    """{archetype: n} -> {archetype: split}. Each split first gets one archetype, then each archetype (largest
    first, seeded tie order) goes to the split furthest below its target share."""
    names = [s for s, _ in fractions]
    target = {s: f for s, f in fractions}
    total = sum(archetype_counts.values())
    order = sorted(archetype_counts, key=lambda a: (-archetype_counts[a], _order(a, seed)))
    got, out = {s: 0 for s in names}, {}
    for a in order:
        empty = [s for s in names if got[s] == 0]
        if empty:
            s = empty[0]
        else:
            s = max(names, key=lambda s: (target[s] * total - got[s]) / (target[s] * total))
        out[a] = s
        got[s] += archetype_counts[a]
    return out


def load_worlds(domains=None, *, fractions=DEFAULT_FRACTIONS, seed=SPLIT_SEED, key=ARCH_KEY):
    if domains is None:
        domains = sorted(p.name for p in POPULATIONS.iterdir() if p.is_dir())
    recs = _records(domains)
    counts = {}
    for rec, kind in recs:
        if kind == "in":
            a = archetype_of(rec, key)
            counts[a] = counts.get(a, 0) + 1
    split_of = assign(counts, fractions, seed)
    worlds = []
    for rec, kind in recs:
        a = archetype_of(rec, key)
        worlds.append(to_world(rec, split_of[a] if kind == "in" else "OOD", a))
    return worlds


def by_split(worlds):
    out = {}
    for w in worlds:
        out.setdefault(w["split"], []).append(w)
    return out


def _ident_strings(w):
    """Strings that identify one buyer. Pool texts shared by design (openers, objections, pains) are not here:
    L2's 5-gram leakage lint keeps them out of prompt edits."""
    p = w["persona"] if isinstance(w["persona"], dict) else {}
    co = (p.get("company") or {}).get("name")
    title = (p.get("role") or {}).get("title")
    out = {"world_id": w["world_id"], "hash": w["hash"]}
    if co:
        out["company"] = co
    if p.get("name") and title and co:
        out["persona_line"] = f"{p['name']}, {title} at {co}"
    if p.get("id") and p.get("id") != w["world_id"]:
        out["record_id"] = p["id"]
    return out


def leakage_scan(worlds):
    seen = {}
    for w in worlds:
        for field, s in _ident_strings(w).items():
            seen.setdefault(s, []).append((field, w["split"], w["world_id"]))
    hits = []
    for s, occ in sorted(seen.items()):
        splits = sorted({o[1] for o in occ})
        if len(splits) > 1:
            hits.append({"string": s, "field": occ[0][0], "splits": splits, "world_ids": sorted({o[2] for o in occ})})
    return hits
