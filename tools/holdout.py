"""Held-out data lives outside git: this script brings it back from a local store and proves it byte-identical.

Control header (factory-loops §0 L2)
  tier: T1 (held-out data in a shared clone voids SELECT, LOCK, OOD and B14 as measurements)
  incident class: a held-out file is tracked, or a regenerated file differs from the one the bench measured on
  expected block rate: 0 on a clean tree; `check` fails only after an undeclared change to the generator,
  a domain pack, the seed or a stored file (then `capture` records the deliberate change)
  model-assumption: none (no model calls)

Held-out files (HELD): never tracked, all in .gitignore.
  generated  assets/buyers/populations/<domain>/*  from assets/buyers/generate.py --domain <d> --seed <seed>
             bench/blind/worlds.jsonl              from bench/blind/build.py (dumps(build()))
  stored     the blind builder and its README, the recorded live buyer runs, the B14 r1 transcript fixtures:
             copied byte for byte from <store>/files/

The store (outside every repo): --store, else $COACH_HOLDOUT, else ../../../../local/happyrobot-holdout from
this repo. It holds seeds.json {generator_seed, domains}, manifest.json {files: {path: {kind, sha256}}},
files/<stored paths>.

CLI (from the repo root):
  python -I tools/holdout.py regen   [--store DIR]   write every held file into the tree, then verify
  python -I tools/holdout.py check   [--store DIR] [--no-tree]
        regenerate into a temp dir and compare with the manifest; also the tree copies unless --no-tree;
        and no held path tracked. No writes to the tree.
  python -I tools/holdout.py capture [--store DIR]   record the tree's held files as the new truth
        (after a deliberate regenerate, e.g. a recalibrated domain pack or a fresh seed in seeds.json)
Exit 0 pass, 1 mismatch or missing, 2 usage. Last line of a failure: `next: <exact action>`.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_STORE = os.path.normpath(os.path.join(ROOT, "..", "..", "..", "..", "local", "happyrobot-holdout"))
DOMAINS = ("freight_carrier", "saas_outbound", "b2b_supplier")
POP = "assets/buyers/populations/"
POP_FILES = ("train.jsonl", "validation.jsonl", "ood.jsonl", "hr_scenarios.jsonl", "manifest.json")
BLIND_WORLDS = "bench/blind/worlds.jsonl"
STORED = ("bench/blind/build.py", "bench/blind/README.md",
          "assets/buyers/sanity/live_run.json", "assets/buyers/sanity/live.log",
          "assets/buyers/sanity/check_output.txt", "assets/buyers/sanity/smoke.json",
          "tests/score/twin_b14r1.json", "tests/brain/data/b14r1_lost.json",
          "tests/brain/data/b14r1_tag_replies.json")
# generator inputs copied to the temp dir (generate.py reads only files next to it)
GEN_INPUTS = ("generate.py", "axes.json", "buyers.schema.json", "domains", "prompts")


def is_held(path):
    p = path.replace("\\", "/")
    return p.startswith(POP) or p == BLIND_WORLDS or p in STORED


def kind_of(path):
    return "stored" if path in STORED else "generated"


def held_paths(domains=DOMAINS):
    return [f"{POP}{d}/{f}" for d in domains for f in POP_FILES] + [BLIND_WORLDS, *STORED]


def find_store(arg=None):
    for s in (arg, os.environ.get("COACH_HOLDOUT"), DEFAULT_STORE):
        if s and os.path.isfile(os.path.join(s, "seeds.json")):
            return os.path.abspath(s)
    return None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.write("\n")


def generate_populations(seed, domains):
    """{held path: bytes} for every population file, generated in a temp copy of the generator."""
    src = os.path.join(ROOT, "assets", "buyers")
    out = {}
    with tempfile.TemporaryDirectory() as d:
        for name in GEN_INPUTS:
            s = os.path.join(src, name)
            (shutil.copytree if os.path.isdir(s) else shutil.copy2)(s, os.path.join(d, name))
        for dom in domains:
            r = subprocess.run([sys.executable, "-I", os.path.join(d, "generate.py"), "--domain", dom,
                                "--seed", str(seed)], capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(f"generate.py --domain {dom} failed: {r.stderr.strip()[-400:]}")
            for f in POP_FILES:
                with open(os.path.join(d, "populations", dom, f), "rb") as fh:
                    out[f"{POP}{dom}/{f}"] = fh.read()
    return out


def blind_worlds(build_py):
    """bench/blind/worlds.jsonl bytes from a given build.py (its dumps(build()), as build.py itself writes)."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    sys.dont_write_bytecode = True  # no __pycache__ next to the store's build.py
    spec = importlib.util.spec_from_file_location("_holdout_blind_build", build_py)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.dumps(mod.build()).encode("utf-8")


def expected(store):
    """{held path: bytes} rebuilt from the store alone (seed + stored files)."""
    seeds = read_json(os.path.join(store, "seeds.json"))
    out = generate_populations(seeds["generator_seed"], seeds["domains"])
    for p in STORED:
        with open(os.path.join(store, "files", *p.split("/")), "rb") as f:
            out[p] = f.read()
    out[BLIND_WORLDS] = blind_worlds(os.path.join(store, "files", "bench", "blind", "build.py"))
    return out


def tracked_held():
    r = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True)
    return [p for p in r.stdout.splitlines() if is_held(p)] if r.returncode == 0 else []


def compare(store, files, what):
    man = read_json(os.path.join(store, "manifest.json"))["files"]
    bad = []
    for p in sorted(set(man) | set(files)):
        if p not in man:
            bad.append(f"{what}: {p}: not in the store manifest")
        elif p not in files:
            bad.append(f"{what}: {p}: missing")
        elif sha(files[p]) != man[p]["sha256"]:
            bad.append(f"{what}: {p}: sha256 {sha(files[p])[:16]} != manifest {man[p]['sha256'][:16]}")
    return bad


def tree_files(paths):
    out = {}
    for p in paths:
        fp = os.path.join(ROOT, *p.split("/"))
        if os.path.isfile(fp):
            with open(fp, "rb") as f:
                out[p] = f.read()
    return out


def cmd_check(store, no_tree):
    bad = [f"tracked: {p}" for p in tracked_held()]
    exp = expected(store)
    bad += compare(store, exp, "regenerated")
    if not no_tree:
        bad += compare(store, tree_files(read_json(os.path.join(store, "manifest.json"))["files"]), "tree")
    if bad:
        print("\n".join(bad))
        print("next: if the change was deliberate (generator, domain pack, seed, stored file), run "
              "`python -I tools/holdout.py capture`; else `python -I tools/holdout.py regen`; tracked: "
              "`git rm --cached <path>`")
        return 1
    print(f"check: OK ({len(exp)} held files match the store manifest, none tracked)")
    return 0


def cmd_regen(store):
    exp = expected(store)
    bad = compare(store, exp, "regenerated")
    if bad:
        print("\n".join(bad))
        print("next: the store and the generator disagree; regenerate deliberately and run "
              "`python -I tools/holdout.py capture`")
        return 1
    for p, data in exp.items():
        fp = os.path.join(ROOT, *p.split("/"))
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "wb") as f:
            f.write(data)
    print(f"regen: wrote {len(exp)} held files, all match the store manifest")
    return cmd_check(store, no_tree=False)


def cmd_capture(store):
    os.makedirs(store, exist_ok=True)
    seeds_path = os.path.join(store, "seeds.json")
    if not os.path.isfile(seeds_path):
        print(f"no {seeds_path}\nnext: write it as {{\"generator_seed\": <int>, \"domains\": [...]}}")
        return 1
    seeds = read_json(seeds_path)
    paths = held_paths(seeds["domains"])
    have = tree_files(paths)
    missing = [p for p in paths if p not in have]
    if missing:
        print("\n".join(f"missing in the tree: {p}" for p in missing))
        print("next: python -I tools/holdout.py regen (or regenerate the missing files), then capture")
        return 1
    for p in STORED:
        dst = os.path.join(store, "files", *p.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(have[p])
    write_json(os.path.join(store, "manifest.json"),
               {"version": 1, "files": {p: {"kind": kind_of(p), "sha256": sha(have[p])} for p in paths}})
    print(f"capture: recorded {len(paths)} held files")
    return cmd_check(store, no_tree=False)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools/holdout.py")
    ap.add_argument("cmd", choices=("regen", "check", "capture"))
    ap.add_argument("--store")
    ap.add_argument("--no-tree", action="store_true", help="check: skip the tree copies")
    a = ap.parse_args(argv)
    store = os.path.abspath(a.store) if a.cmd == "capture" and a.store else find_store(a.store)
    if store is None:
        print("no held-out store found (--store, $COACH_HOLDOUT, or the default sibling path)\n"
              "next: on the engine machine pass --store <dir>; teammate clones carry no held-out data by design")
        return 2
    if a.cmd == "check":
        return cmd_check(store, a.no_tree)
    return cmd_regen(store) if a.cmd == "regen" else cmd_capture(store)


if __name__ == "__main__":
    sys.exit(main())
