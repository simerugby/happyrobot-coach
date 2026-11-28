"""Pre-register the TRAIN 8 / SELECT 6 / LOCK 6 split of the 20 public tests by a seeded hash -> nimbus/prereg.json.

Order = sha256("<seed>:<test_id>") ascending; first 8 TRAIN, next 6 SELECT, last 6 LOCK. Refuses to overwrite an
existing prereg (a split is fixed before the first change). Input: a JSON list of test ids, or of objects with
an "id" field (the get_adversarial_tests output saved to a file).
"""
import datetime
import hashlib
import json
import os

SIZES = (("TRAIN", 8), ("SELECT", 6), ("LOCK", 6))
SEED = 20261128


def split(test_ids, seed=SEED):
    ids = sorted(set(str(t) for t in test_ids))
    if len(ids) != sum(n for _, n in SIZES):
        raise ValueError(f"need {sum(n for _, n in SIZES)} distinct test ids, got {len(ids)}")
    order = sorted(ids, key=lambda t: hashlib.sha256(f"{seed}:{t}".encode()).hexdigest())
    out, i = {}, 0
    for name, n in SIZES:
        out[name] = sorted(order[i:i + n])
        i += n
    return out


def build(test_ids, seed=SEED, L_keep=20, n_max=36, own_buyers="none: no create-test MCP tool seen yet"):
    s = split(test_ids, seed)
    digest = hashlib.sha256(json.dumps(s, sort_keys=True).encode()).hexdigest()
    return {"seed": seed, "splits": s, "splits_sha256": digest, "L_keep": L_keep, "n_max": n_max,
            "metric": "per-pair EUR sign (mixture_L) + cluster-bootstrap EUR CI by test",
            "lock_rule": "LOCK never read in diagnosis; run at most twice (final health check included)",
            "own_buyers": own_buyers,
            "created_at": datetime.datetime.now().isoformat(timespec="seconds")}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tests_json")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "prereg.json"))
    ap.add_argument("--seed", type=int, default=SEED)
    a = ap.parse_args(argv)
    if os.path.exists(a.out):
        print(f"prereg: {a.out} exists; refuse to overwrite\nnext: keep it, or delete it only before the first change")
        return 2
    with open(a.tests_json, encoding="utf-8") as fh:
        raw = json.load(fh)
    if isinstance(raw, dict):
        raw = next((v for v in raw.values() if isinstance(v, list)), [])
    ids = [t["id"] if isinstance(t, dict) else t for t in raw]
    p = build(ids, a.seed)
    with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(p, fh, indent=1, sort_keys=True)
    print(f"prereg: {a.out} sha256={p['splits_sha256'][:12]} " +
          " ".join(f"{k}={len(v)}" for k, v in p["splits"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
