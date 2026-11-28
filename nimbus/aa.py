"""Offline A/A and power check of the gate, from champion runs only: python -I nimbus/aa.py [champion_dir] [--splits 200]

A/A: each gate test's v6 runs are shuffled and cut into two equal halves (arm A, arm B, an odd run dropped); both arms
go through decide.decide with the live prereg. Every KEEP is a false KEEP, every ROLLBACK a false ROLLBACK.
Power: the same splits, with arm B lifted by +d sales per 20 runs (a lost run becomes a sale worth that test's median
sold EUR in the champion runs; tests with no sale in the champion runs are not lifted).
Also reports, per split, a sign-flip permutation test (one-sided, by test) on the mean EUR difference per pair, the
stage-2 test proposed in DEPTH-PROMPTS C9, so its false-KEEP rate is read on the same data. No new runs, no network.
"""
import argparse
import json
import os
import random
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nimbus import decide, score  # noqa: E402

SEED = 20261128


def gate_tests(prereg):
    lang = decide.own_langs()
    g = set(prereg["splits"]["SELECT"])
    gl = prereg.get("gate_own_lang")
    g |= {t for t in prereg.get("own", {}).get("SELECT", []) if not gl or lang.get(t) == gl}
    return g - set(prereg.get("gate_exclude", []))


def split(runs, rng):
    """{test: runs} -> (A, B) with equal halves per test, re-indexed."""
    a, b = {}, {}
    for t, rs in runs.items():
        rs = rs[:]
        rng.shuffle(rs)
        h = len(rs) // 2
        if h:
            a[t], b[t] = rs[:h], rs[h:2 * h]
    return a, b


def lift(b, d, champ, rng):
    """Arm B with +d sales per 20 runs on average: each unsold run becomes a sale with probability q."""
    sold_val = {t: statistics.median([r["value_eur"] for r in rs if r["value_eur"] > 0])
                for t, rs in champ.items() if any(r["value_eur"] > 0 for r in rs)}
    n = sum(len(rs) for rs in b.values())
    lost = [(t, i) for t, rs in b.items() for i, r in enumerate(rs) if r["value_eur"] <= 0 and t in sold_val]
    q = min(1.0, d * n / 20 / max(1, len(lost)))
    out = {t: [dict(r) for r in rs] for t, rs in b.items()}
    for t, i in lost:
        if rng.random() < q:
            out[t][i].update(value_eur=sold_val[t], sold=True)
    return out


def perm_p(a, b, rng, n_perm=2000):
    """One-sided sign-flip permutation p for mean(B - A) > 0, flipping whole tests."""
    diffs = []
    for t in sorted(set(a) & set(b)):
        k = min(len(a[t]), len(b[t]))
        if k:
            diffs.append(sum(b[t][i]["value_eur"] - a[t][i]["value_eur"] for i in range(k)))
    obs = sum(diffs)
    if not diffs:
        return 1.0
    hits = sum(1 for _ in range(n_perm) if sum(x if rng.random() < 0.5 else -x for x in diffs) >= obs)
    return (hits + 1) / (n_perm + 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("champion_dir", nargs="?", default=os.path.join(ROOT, "runs", "nimbus", "development-branch"))
    ap.add_argument("--splits", type=int, default=200)
    ap.add_argument("--lifts", default="0,1,2,3")
    a = ap.parse_args(argv)
    pre = json.load(open(os.path.join(ROOT, "nimbus", "prereg.json"), encoding="utf-8"))
    F = score.load_fields(os.path.join(ROOT, "nimbus", "fields.json"))
    P = score.load_policy(os.path.join(ROOT, "nimbus", "policy.json"))
    g = gate_tests(pre)
    champ = {t: [r for r in rs if r["sold"] is not None] for t, rs in score.score_dir(a.champion_dir, F, P).items() if t in g}
    reps = sorted(len(rs) for rs in champ.values())
    print(f"champion {a.champion_dir}: {len(champ)} gate tests, runs per test {reps[0]}-{reps[-1]}, splits {a.splits}")
    print("lift (+sales/20) | pairs | decide KEEP | decide ROLLBACK | ROLLBACK reasons | perm p<0.05")
    for d in [int(x) for x in a.lifts.split(",")]:
        rng = random.Random(SEED + d)
        keep = rb = perm = pairs = 0
        reasons = {}
        for _ in range(a.splits):
            A, B = split(champ, rng)
            if d:
                B = lift(B, d, champ, rng)
            v = decide.decide(A, B, pre)
            pairs += v["pairs"]
            keep += v["decision"] == "KEEP"
            if v["decision"] == "ROLLBACK":
                rb += 1
                reasons[v["reason"]] = reasons.get(v["reason"], 0) + 1
            perm += perm_p(A, B, rng) < 0.05
        n = a.splits
        print(f"+{d} | {pairs / n:.0f} | {keep / n:.1%} | {rb / n:.1%} | "
              f"{', '.join(f'{k} {v}' for k, v in sorted(reasons.items())) or '-'} | {perm / n:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
