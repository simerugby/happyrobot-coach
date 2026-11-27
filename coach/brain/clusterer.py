"""Clusterer (L6): plain-code reduce of Tags into failure modes (G02: the reduce is code, never a model).

cluster(tags, archetype_of=None) -> list[{code, count, agent_share, req_ids, archetypes}]

count       tags carrying the code, whatever their triage (code NONE is not a mode)
agent_share the share of those tags triaged agent: a code seen mostly in unwinnable or simulator calls
            is not a prompt fix
req_ids     sorted; archetypes: sorted distinct archetypes of those calls (archetype_of: dict or callable)
Order: process losses first (S03), then count x agent_share, then count, then code. A code's loss is the
majority loss of its tags, ties to process.
"""
from coach import contracts
from coach.brain import system as S


def cluster(tags, archetype_of=None):
    arch = S.archetype_lookup(archetype_of)
    groups = {}
    for t in tags:
        contracts.validate("Tag", t)
        if t["code"] == "NONE":
            continue
        groups.setdefault(t["code"], []).append(t)
    out = []
    for code, ts in groups.items():
        n = len(ts)
        agents = sum(1 for t in ts if t["triage"] == "agent")
        price = sum(1 for t in ts if t["loss"] == "price")
        archs = sorted({a for a in (arch(t["req_id"]) for t in ts) if a})
        out.append(({"code": code, "count": n, "agent_share": agents / n,
                     "req_ids": sorted(t["req_id"] for t in ts), "archetypes": archs},
                    price > n - price))
    out.sort(key=lambda x: (x[1], -x[0]["count"] * x[0]["agent_share"], -x[0]["count"], x[0]["code"]))
    return [c for c, _ in out]
