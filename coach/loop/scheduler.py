"""Pair schedule (STRATEGY §4 "Pairing"): both arms run each scenario x replicate in one batch, in
alternating order, round-robin over archetypes; every scenario runs once before any replicate repeats."""


def scenarios(worlds, caps, adversary_models):
    """One scenario per world x cap x adversary model, ordered round-robin over archetypes (sorted names)."""
    by_arch = {}
    for w in worlds:
        for cap in caps:
            for adv in adversary_models:
                by_arch.setdefault(w["archetype"], []).append((w, cap, adv))
    queues = [by_arch[a] for a in sorted(by_arch)]
    out, i = [], 0
    while any(i < len(q) for q in queues):
        out += [q[i] for q in queues if i < len(q)]
        i += 1
    return out


def schedule(worlds, caps, adversary_models, n, start=0):
    """Pair specs start..start+n-1. Spec idx j: scenario j % S, replicate j // S, champion first on even j."""
    sc = scenarios(worlds, caps, adversary_models)
    if not sc:
        return []
    out = []
    for j in range(start, start + n):
        w, cap, adv = sc[j % len(sc)]
        out.append({"idx": j, "world": w, "archetype": w["archetype"], "cap": cap, "adversary_model": adv,
                    "replicate": j // len(sc), "first": "champion" if j % 2 == 0 else "candidate",
                    "attempt": 0, "scenario": f"{w['world_id']}@{cap}@{adv}"})
    return out


def n_scenarios(worlds, caps, adversary_models):
    return len(worlds) * len(caps) * len(adversary_models)


def requests(spec, champion_arm, candidate_arm, engine, gate_id):
    """The spec's two RunRequests, in its arm order, sharing one pair_id. Req ids are deterministic."""
    pair_id = f"{gate_id}:p{spec['idx']}" + (f"~{spec['attempt']}" if spec["attempt"] else "")
    arms = [champion_arm, candidate_arm] if spec["first"] == "champion" else [candidate_arm, champion_arm]
    return [{"req_id": f"{pair_id}:{a['arm']}", "pair_id": pair_id, "arm": dict(a), "world": spec["world"],
             "cap": spec["cap"], "adversary_model": spec["adversary_model"], "replicate": spec["replicate"],
             "engine": engine} for a in arms]
