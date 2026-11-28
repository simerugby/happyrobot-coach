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
            # renumber repeats: decide pairs by repeat number, so each half must count 1..h
            a[t] = [dict(r, repeat=i + 1) for i, r in enumerate(rs[:h])]
            b[t] = [dict(r, repeat=i + 1) for i, r in enumerate(rs[h:2 * h])]
    return a, b


def lift(b, d, champ, rng):
    """Arm B with +d sales per 20 runs on average: each unsold run becomes a sale with probability q."""
    sold_val = {t: statistics.median([r["value_eur"] for r in rs if r["value_eur"] > 0])
                for t, rs in champ.items() if any(r["value_eur"] > 0 for r in rs)}
    n = sum(len(rs) for t, rs in b.items() if t in champ)  # gate runs only
    lost = [(t, i) for t, rs in b.items() for i, r in enumerate(rs) if r["value_eur"] <= 0 and t in sold_val]
    q = min(1.0, d * n / 20 / max(1, len(lost)))
    out = {t: [dict(r) for r in rs] for t, rs in b.items()}
    for t, i in lost:
        if rng.random() < q:
            out[t][i].update(value_eur=sold_val[t], sold=True)
    return out


def flag_sign_p(a, b, flag="price_mismatch"):
    """One-sided exact sign test over pairs (all tests) where exactly one arm ordered with the flag: p of B >= observed."""
    from math import comb
    x = y = 0
    for t in sorted(set(a) & set(b)):
        for i in range(min(len(a[t]), len(b[t]))):
            fa = bool(a[t][i]["orders"] and a[t][i]["flags"].get(flag))
            fb = bool(b[t][i]["orders"] and b[t][i]["flags"].get(flag))
            x += fb and not fa
            y += fa and not fb
    n = x + y
    return sum(comb(n, j) for j in range(x, n + 1)) / 2 ** n if n else 1.0


def flag_excess(a, b, flag="price_mismatch"):
    """(candidate - champion flagged paired runs with an order, paired runs with an order on either arm)."""
    x = y = n = 0
    for t in sorted(set(a) & set(b)):
        for i in range(min(len(a[t]), len(b[t]))):
            fa = bool(a[t][i]["orders"] and a[t][i]["flags"].get(flag))
            fb = bool(b[t][i]["orders"] and b[t][i]["flags"].get(flag))
            x += fb
            y += fa
            n += bool(a[t][i]["orders"] or b[t][i]["orders"])
    return x - y, n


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
    ap.add_argument("champion_dir", nargs="*", default=[os.path.join(ROOT, "runs", "nimbus", "development-branch")],
                    help="one or more v6 run folders; runs of the same test are pooled (full race size)")
    ap.add_argument("--splits", type=int, default=200)
    ap.add_argument("--lifts", default="0,1,2,3")
    a = ap.parse_args(argv)
    pre = json.load(open(os.path.join(ROOT, "nimbus", "prereg.json"), encoding="utf-8"))
    F = score.load_fields(os.path.join(ROOT, "nimbus", "fields.json"))
    P = score.load_policy(os.path.join(ROOT, "nimbus", "policy.json"))
    g = gate_tests(pre)
    full = {}
    for d in a.champion_dir:
        for t, rs in score.score_dir(d, F, P).items():
            full.setdefault(t, []).extend(r for r in rs if r["sold"] is not None)
    champ = {t: rs for t, rs in full.items() if t in g}  # lift and power read the gate tests
    reps = sorted(len(rs) for rs in champ.values())
    print(f"champion {', '.join(os.path.basename(x) for x in a.champion_dir)}: {len(champ)} gate tests, runs per test {reps[0]}-{reps[-1]}, splits {a.splits}")
    print("lift (+sales/20) | pairs | decide KEEP | decide ROLLBACK | ROLLBACK reasons | perm p<0.05 | price_mismatch sign p<0.05 | scaled margin max(3, 5% of order pairs)")
    for d in [int(x) for x in a.lifts.split(",")]:
        rng = random.Random(SEED + d)
        keep = rb = perm = pairs = sig = scaled = 0
        reasons = {}
        for _ in range(a.splits):
            A, B = split(full, rng)  # every test, as in a real decision: invariant flags count over all paired runs
            if d:
                B = lift(B, d, champ, rng)
            v = decide.decide(A, B, pre)
            pairs += v["pairs"]
            keep += v["decision"] == "KEEP"
            if v["decision"] == "ROLLBACK":
                rb += 1
                reasons[v["reason"]] = reasons.get(v["reason"], 0) + 1
            perm += perm_p({t: A[t] for t in A if t in g}, {t: B[t] for t in B if t in g}, rng) < 0.05
            sig += flag_sign_p(A, B) < 0.05
            ex, no = flag_excess(A, B)
            scaled += ex >= max(3, -(-5 * no // 100))
        n = a.splits
        print(f"+{d} | {pairs / n:.0f} | {keep / n:.1%} | {rb / n:.1%} | "
              f"{', '.join(f'{k} {v}' for k, v in sorted(reasons.items())) or '-'} | {perm / n:.1%} | {sig / n:.1%} | {scaled / n:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
