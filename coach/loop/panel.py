"""The per-round SELECT panel (orchestrator decision, 2026-11-27).

Each round gates on a stratified sample of SELECT: about n_max/2 scenarios (world x cap x adversary model;
REVIEW-FINDINGS #4 #40: a panel of n_max scenarios lands a KEEP only at pair n_max), whole worlds only, allocated over archetypes by largest remainder, and drawn deterministically from the panel
seed that the PREREG ledger line carries (Prereg.guard.panel). Every world of the sample therefore runs once
inside n_max, so the gate's "no KEEP before every scenario ran once" rule can be met and a KEEP is reachable.
Different rounds draw different samples (the seed is salted with the round key); Coverage reports how much
of SELECT the rounds have touched.
"""
import hashlib

RULE = "stratified_by_archetype_and_floor"   # N1: walk worlds capped at WALK_SHARE
PANEL_SHARE = 2      # REVIEW-FINDINGS #4 #40: the panel holds about n_max / 2 scenarios
PER_WORLD = 4        # STRATEGY §4/§5: 2 caps x 2 adversary models per world (wiring.CAPS x wiring.ADVERSARY_MODELS)
WALK_SHARE = 1 / 6   # the bank's declared infeasible share: one floor level of six (assets/buyers/axes.json, D10)


def _u(*parts):
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def seed_for(splits_hash):
    """The panel seed, derived from the pre-registered splits hash (no free constant)."""
    return _u("panel", splits_hash)[:16]


def n_worlds(n_max, per_world=PER_WORLD):
    """Worlds per panel: whole worlds filling about n_max / PANEL_SHARE scenarios, at least one."""
    return max(1, (int(n_max) // PANEL_SHARE) // max(1, int(per_world)))


def scenarios(n_max, per_world=PER_WORLD):
    """Scenarios per panel: a gate cannot KEEP before it has run each of them once."""
    return n_worlds(n_max, per_world) * max(1, int(per_world))


def spec(seed, n_max, caps, adversary_models):
    """Prereg.guard.panel: what the PREREG line pre-registers about the per-round panel."""
    per_world = len(caps) * len(adversary_models)
    return {"rule": RULE, "seed": seed, "max_pairs": int(n_max), "worlds": n_worlds(n_max, per_world)}


def allocate(counts, n):
    """{archetype: quota} summing to min(n, total), proportional by largest remainder; ties by name.
    With n >= the number of archetypes every archetype gets at least one world."""
    total = sum(counts.values())
    n = min(int(n), total)
    if n <= 0 or not total:
        return {a: 0 for a in counts}
    names = sorted(counts)
    floor = {a: 0 for a in names}
    if n >= len(names):
        floor = {a: 1 for a in names}
    rest = n - sum(floor.values())
    room = {a: counts[a] - floor[a] for a in names}
    room_total = sum(room.values())
    exact = {a: (rest * room[a] / room_total if room_total else 0.0) for a in names}
    q = {a: floor[a] + min(room[a], int(exact[a])) for a in names}
    left = n - sum(q.values())
    order = sorted(names, key=lambda a: (-(exact[a] - int(exact[a])), a))
    i = 0
    while left > 0 and order:
        a = order[i % len(order)]
        if q[a] < counts[a]:
            q[a] += 1
            left -= 1
        i += 1
        if i > 4 * len(order) * max(1, n):   # pragma: no cover - only when every archetype is full
            break
    return q


def sample(worlds, n_worlds, seed, key):
    """n_worlds of `worlds`, stratified by archetype, the same for the same (seed, key)."""
    by = {}
    for w in worlds:
        by.setdefault(w["archetype"], []).append(w)
    quota = allocate({a: len(v) for a, v in by.items()}, n_worlds)
    ranked = {a: sorted(by[a], key=lambda w: _u(seed, key, w["world_id"])) for a in by}
    out = {a: ranked[a][:quota[a]] for a in sorted(by)}
    # stratified by floor too (N1, READINESS risk 3): at most WALK_SHARE of the seats go to infeasible worlds;
    # an excess walker gives its seat to the next feasible world of its own archetype, in seeded order
    cap = int(sum(quota.values()) * WALK_SHARE + 1e-9)
    walkers = sorted((w for a in out for w in out[a] if w.get("expect") == "walk"),
                     key=lambda w: _u(seed, key, "walk", w["world_id"]))
    for w in walkers[cap:]:
        a = w["archetype"]
        spare = [x for x in ranked[a] if x.get("expect") != "walk" and x not in out[a]]
        if spare:
            out[a] = [spare[0] if x is w else x for x in out[a]]
    return sorted((w for a in out for w in out[a]), key=lambda w: w["world_id"])


class Panel:
    """panel(key) -> the worlds a gate runs on. key is the gate id ("r3-card-...", "watch-...")."""

    def __init__(self, select_worlds, panel_spec):
        self.worlds = list(select_worlds)
        self.spec = dict(panel_spec)
        self.seen = set()

    def __call__(self, key):
        ws = sample(self.worlds, self.spec["worlds"], self.spec["seed"], key)
        self.seen |= {w["world_id"] for w in ws}
        return ws

    def coverage(self):
        """Full-SELECT coverage across the rounds drawn so far."""
        total = len({w["world_id"] for w in self.worlds})
        return {"worlds_seen": len(self.seen), "worlds_total": total,
                "share": round(len(self.seen) / total, 4) if total else 0.0, "rule": self.spec["rule"],
                "seed": self.spec["seed"], "worlds_per_round": self.spec["worlds"]}
