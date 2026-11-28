"""Pair schedule (STRATEGY §4 "Pairing"): both arms run each scenario x replicate in one batch, in
alternating order, round-robin over archetypes; every scenario runs once before any replicate repeats.

Arm order (NIGHT2 #6): `first` alternates over (archetype index + position in its archetype's queue +
replicate), so every archetype has each arm first within +-1 per replicate. A global j % 2 tied the parity to
the archetype whenever the archetype count was even, so any order effect (which arm waits under the process
cap, which arm a 429 storm lands on) fell entirely on single archetypes, the nets guard:archetype reads.

Scenarios per world (NIGHT2 #1): `per_world` (None = every cap x adversary model) lets a small gate run fewer
(cap, model) scenarios per world, rotated over the worlds of an archetype so caps and models stay balanced,
instead of a panel that drops whole archetypes."""

PANEL_SHARE = 2   # panel.PANEL_SHARE: a gate's panel holds about n_max / 2 scenarios


def per_world_for(n_worlds, caps, adversary_models, n_max):
    """Scenarios per world for a gate on n_worlds worlds: None (every cap x model) while the panel fits in
    n_max / PANEL_SHARE, else as many as fit, at least one."""
    full = max(1, len(caps) * len(adversary_models))
    room = int(n_max) // PANEL_SHARE
    if n_worlds <= 0 or n_worlds * full <= max(room, n_worlds):
        return None
    return max(1, min(full, room // n_worlds))


def _meta(worlds, caps, adversary_models, per_world=None):
    """[(world, cap, adv, archetype index, position in its archetype's queue)], round-robin over archetypes."""
    combos = [(cap, adv) for cap in caps for adv in adversary_models]
    k = len(combos) if per_world is None else max(1, min(len(combos), int(per_world)))
    by_arch, ordinal = {}, {}
    for w in worlds:
        a = w["archetype"]
        o = ordinal.get(a, 0)
        ordinal[a] = o + 1
        picked = combos if k == len(combos) else [combos[(o * k + t) % len(combos)] for t in range(k)]
        for cap, adv in picked:
            by_arch.setdefault(a, []).append((w, cap, adv))
    names = sorted(by_arch)
    out, i = [], 0
    while any(i < len(by_arch[a]) for a in names):
        out += [by_arch[a][i] + (ai, i) for ai, a in enumerate(names) if i < len(by_arch[a])]
        i += 1
    return out


def scenarios(worlds, caps, adversary_models, per_world=None):
    """One scenario per world x cap x adversary model (per_world of them per world when set), ordered
    round-robin over archetypes (sorted names)."""
    return [m[:3] for m in _meta(worlds, caps, adversary_models, per_world)]


def schedule(worlds, caps, adversary_models, n, start=0, per_world=None):
    """Pair specs start..start+n-1. Spec idx j: scenario j % S, replicate j // S; champion first when
    (archetype index + queue position + replicate) is even (NIGHT2 #6)."""
    sc = _meta(worlds, caps, adversary_models, per_world)
    if not sc:
        return []
    out = []
    for j in range(start, start + n):
        w, cap, adv, ai, pos = sc[j % len(sc)]
        rep = j // len(sc)
        out.append({"idx": j, "world": w, "archetype": w["archetype"], "cap": cap, "adversary_model": adv,
                    "replicate": rep, "first": "champion" if (ai + pos + rep) % 2 == 0 else "candidate",
                    "attempt": 0, "scenario": f"{w['world_id']}@{cap}@{adv}"})
    return out


def n_scenarios(worlds, caps, adversary_models, per_world=None):
    full = len(caps) * len(adversary_models)
    k = full if (per_world is None or not full) else max(1, min(full, int(per_world)))
    return len(worlds) * k


def requests(spec, champion_arm, candidate_arm, engine, gate_id):
    """The spec's two RunRequests, in its arm order, sharing one pair_id. Req ids are deterministic."""
    pair_id = f"{gate_id}:p{spec['idx']}" + (f"~{spec['attempt']}" if spec["attempt"] else "")
    arms = [champion_arm, candidate_arm] if spec["first"] == "champion" else [candidate_arm, champion_arm]
    return [{"req_id": f"{pair_id}:{a['arm']}", "pair_id": pair_id, "arm": dict(a), "world": spec["world"],
             "cap": spec["cap"], "adversary_model": spec["adversary_model"], "replicate": spec["replicate"],
             "engine": engine} for a in arms]
