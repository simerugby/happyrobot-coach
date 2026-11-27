"""Builders for gate tests: Outcome, Pair and Prereg dicts that validate against coach.contracts."""


def outcome(req_id, sold, revenue=None, violations=(), ambiguous=False):
    rev = float(sold or 0) if revenue is None else float(revenue)
    return {"req_id": req_id, "sold": sold, "revenue": rev, "floor_ok": True, "rounds": 3,
            "violations": list(violations), "ambiguous": ambiguous, "evidence": []}


def pair(pid, champ_sold, cand_sold, arch="a0", world=None, rep=0, cand_viol=(), champ_rev=None,
         cand_rev=None, champ_amb=False, cand_amb=False):
    return {"pair_id": pid, "world_id": world or f"{arch}-w0", "archetype": arch, "replicate": rep,
            "champion": outcome(pid + "/h", champ_sold, champ_rev, ambiguous=champ_amb),
            "candidate": outcome(pid + "/c", cand_sold, cand_rev, cand_viol, ambiguous=cand_amb)}


def prereg(n_max=120, metric="close", guard="revenue"):
    return {"metric": metric, "guard": guard, "L_keep": 20, "n_max": n_max, "K": 1, "caps": [8, 20],
            "adversary_models": ["claude-haiku-5-5"], "splits_hash": "s" * 16, "northstars": [],
            "invariants_hash": "i" * 16, "policy_hash": "o" * 16}


def strong_pairs(n_win, n_tie=0, archs=("a0", "a1", "a2"), start=0):
    """n_win pairs only the candidate sold, n_tie pairs both sold, spread round-robin over archetypes."""
    out = []
    for i in range(n_win + n_tie):
        a = archs[i % len(archs)]
        h, c = (0, 1) if i < n_win else (1, 1)
        out.append(pair(f"p{start + i:04d}", h, c, arch=a, world=f"{a}-w{i % 2}", rep=i // 6))
    return out
