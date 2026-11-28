"""Run-level evidence for judges, since runs/ is gitignored: python -I nimbus/evidence.py [branch_dir ...]

Writes evidence/<branch>.jsonl with one row per saved run: test label and id, split, repeat, branch, run_id,
commit_id, status, sold, EUR, orders and the invariant flags that fired. No message text is kept: transcripts stay
out of the repo (SELECT and LOCK are read as outcomes only). With no arguments, every run folder under runs/nimbus/.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nimbus import score  # noqa: E402

RUNS = os.path.join(ROOT, "runs", "nimbus")
OUT = os.path.join(ROOT, "evidence")


def splits():
    """{test_id: split}: public TRAIN/SELECT/LOCK and own SELECT/LOCK from prereg, own TRAIN from own_buyers.json."""
    m = {}
    pre_path = os.path.join(ROOT, "nimbus", "prereg.json")
    if os.path.exists(pre_path):
        with open(pre_path, encoding="utf-8") as fh:
            pre = json.load(fh)
        for s, ids in pre.get("splits", {}).items():
            m.update({t: s for t in ids})
        for s, ids in pre.get("own", {}).items():
            m.update({t: "own " + s for t in ids})
    own_path = os.path.join(ROOT, "nimbus", "own_buyers.json")
    if os.path.exists(own_path):
        with open(own_path, encoding="utf-8") as fh:
            for x in json.load(fh):
                if x.get("id") and x.get("split") == "TRAIN":
                    m.setdefault(x["id"], "own TRAIN")
    return m


def run_dirs(root=RUNS):
    """Every folder under root that holds <test>-<n>.json run dumps."""
    out = []
    for d, _, files in os.walk(root):
        if any(f.endswith(".json") and f[:-5].rpartition("-")[2].isdigit() for f in files):
            out.append(d)
    return sorted(out)


def rows(branch_dir, F, P, own, split_of):
    branch = os.path.relpath(branch_dir, RUNS).replace(os.sep, "/")
    for test, runs in score.load_runs(branch_dir).items():
        for r in runs:
            s = score.score_run(r, F, P, own.get(test))
            yield {"test": r.get("test"), "test_id": test, "split": split_of.get(test, "?"), "repeat": r["repeat"],
                   "branch": branch, "run_id": r.get("run_id"), "commit_id": r.get("commit_id"),
                   "status": r.get("status"), "sold": s["sold"], "eur": s["value_eur"], "orders": s["orders"],
                   "flags": sorted(f for f, v in s["flags"].items() if v and s["orders"])}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    dirs = argv or run_dirs()
    F = score.load_fields(os.path.join(ROOT, "nimbus", "fields.json"))
    P = score.load_policy(os.path.join(ROOT, "nimbus", "policy.json"))
    own, split_of = score.load_own(), splits()
    os.makedirs(OUT, exist_ok=True)
    total = 0
    for d in dirs:
        rs = list(rows(d, F, P, own, split_of))
        if not rs:
            continue
        name = rs[0]["branch"].replace("/", "__") + ".jsonl"
        with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="\n") as fh:
            for x in rs:
                fh.write(json.dumps(x, ensure_ascii=False) + "\n")
        sold = sum(1 for x in rs if x["sold"])
        print(f"{name}: {len(rs)} runs, {sold} valued sales, {sum(x['eur'] for x in rs):,.0f} EUR")
        total += len(rs)
    print(f"total: {total} runs in {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
