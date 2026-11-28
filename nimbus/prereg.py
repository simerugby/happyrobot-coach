"""Pre-register the TRAIN 8 / SELECT 6 / LOCK 6 split of the 20 public tests by a seeded hash -> nimbus/prereg.json.

Order = sha256("<seed>:<test_id>") ascending; first 8 TRAIN, next 6 SELECT, last 6 LOCK. Refuses to overwrite an
existing prereg (a split is fixed before the first change). Input: a JSON list of test ids, or of objects with
an "id" field (the get_adversarial_tests output saved to a file).

Own buyers (`--own`): pass the get_adversarial_tests list of `development-branch` after our own tests were merged.
Every id not among the 20 public ones is own; the same hash order puts the first half (rounded up) in own SELECT
and the rest in own LOCK, the public SELECT:LOCK ratio (6:6). There is no own TRAIN: own buyers are never read in
the diagnosis. Refused once own ids are set, or once CHANGELOG.md has a v2+ entry (the first change was logged).

Gate size: n_max = max_repeats x gate tests (public SELECT + own SELECT), computed by decide.py. max_repeats 6:
one repeat of the gate on both arms is 2 batches of at most 20 parallel runs of 20-70 s (README FAQ), so 6 repeats
cost about 14 min per decision at worst, room for more than 15 decisions between 11:30 and 15:50.
"""
import datetime
import hashlib
import json
import os
import re

SIZES = (("TRAIN", 8), ("SELECT", 6), ("LOCK", 6))
SEED = 20261128
MAX_REPEATS = 6
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _order(ids, seed):
    return sorted(ids, key=lambda t: hashlib.sha256(f"{seed}:{t}".encode()).hexdigest())


def _sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def split(test_ids, seed=SEED):
    ids = sorted(set(str(t) for t in test_ids))
    if len(ids) != sum(n for _, n in SIZES):
        raise ValueError(f"need {sum(n for _, n in SIZES)} distinct test ids, got {len(ids)}")
    order = _order(ids, seed)
    out, i = {}, 0
    for name, n in SIZES:
        out[name] = sorted(order[i:i + n])
        i += n
    return out


def build(test_ids, seed=SEED, L_keep=20, max_repeats=MAX_REPEATS):
    s = split(test_ids, seed)
    return {"seed": seed, "splits": s, "splits_sha256": _sha(s), "L_keep": L_keep, "max_repeats": max_repeats,
            "metric": "per-pair EUR sign (mixture_L) + cluster-bootstrap EUR CI by test",
            "gate": "public SELECT + own SELECT; n_max = max_repeats x gate tests",
            "lock_rule": "LOCK never read; run twice only: ~15:00 champion vs v1, then the final health check",
            "own": {"SELECT": [], "LOCK": []},
            "created_at": datetime.datetime.now().isoformat(timespec="seconds")}


def add_own(p, all_ids, seed=SEED):
    """Return p with the own split added. all_ids: every test id now on development-branch."""
    own0 = p.get("own") or {}
    if own0.get("SELECT") or own0.get("LOCK"):
        raise ValueError("own buyers are already registered")
    public = set(sum(p["splits"].values(), []))
    ids = set(str(t) for t in all_ids)
    if not public <= ids:
        raise ValueError(f"public tests missing from the list: {sorted(public - ids)[:3]}")
    order = _order(sorted(ids - public), p.get("seed", seed))
    if not order:
        raise ValueError("no own test ids in the list (only the 20 public ones)")
    h = (len(order) + 1) // 2
    own = {"SELECT": sorted(order[:h]), "LOCK": sorted(order[h:])}
    return dict(p, own=own, own_sha256=_sha(own),
                own_added_at=datetime.datetime.now().isoformat(timespec="seconds"))


def _ids(path):
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    if isinstance(raw, dict):
        raw = next((v for v in raw.values() if isinstance(v, list)), [])
    return [t["id"] if isinstance(t, dict) else t for t in raw]


def _write(path, p):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(p, fh, indent=1, sort_keys=True)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tests_json")
    ap.add_argument("--out", default=os.path.join(ROOT, "nimbus", "prereg.json"))
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--own", action="store_true", help="add own buyers to the existing prereg")
    ap.add_argument("--changelog", default=os.path.join(ROOT, "CHANGELOG.md"))
    a = ap.parse_args(argv)
    if not a.own:
        if os.path.exists(a.out):
            print(f"prereg: {a.out} exists; refuse to overwrite\n"
                  "next: keep it, or delete it only before the first change")
            return 2
        try:
            p = build(_ids(a.tests_json), a.seed)
        except ValueError as e:
            print(f"prereg: {e}\nnext: save only the 20 public tests (before own tests are merged)")
            return 2
        _write(a.out, p)
        print(f"prereg: {a.out} sha256={p['splits_sha256'][:12]} " +
              " ".join(f"{k}={len(v)}" for k, v in p["splits"].items()))
        return 0
    if not os.path.exists(a.out):
        print(f"prereg: {a.out} missing\nnext: write the public split first: prereg.py <tests.json>")
        return 2
    if os.path.exists(a.changelog):
        with open(a.changelog, encoding="utf-8") as fh:
            if re.search(r"^## v([2-9]|\d{2,}) · ", fh.read(), re.M):
                print("prereg: a change is already logged; own buyers join the gate only before the first change\n"
                      "next: run them as measurement only, never gate on them")
                return 2
    with open(a.out, encoding="utf-8") as fh:
        p = json.load(fh)
    try:
        p = add_own(p, _ids(a.tests_json), a.seed)
    except ValueError as e:
        print(f"prereg: {e}\nnext: save get_adversarial_tests of development-branch after the own-tests merge")
        return 2
    _write(a.out, p)
    print(f"prereg: own SELECT={len(p['own']['SELECT'])} LOCK={len(p['own']['LOCK'])} sha256={p['own_sha256'][:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
