"""`coach.py bench variant`: a teammate generator (team8-live roles/GENERATOR.md) raced against main's proposer on
one TRAIN bundle, printed as the one line a PR body carries.

    coach.py bench variant --bundle <rounds/r<n>> --variant <handle> [--vs main]

Bundle: <dir>/bundle.json = {round, champion: {id, prompt_hash, paragraphs}, records: [RunRecord],
worlds: {req_id: World}}, written by write_bundle; every world is TRAIN (the writer and the reader raise).
Stale: a sibling r<m> bundle with m > n and another champion prints `REBASE: champion changed` (exit 1).
Variant: coach/brain/variants/<handle>/ (found by directory scan), copied to a temp folder outside the repo and
run there as `python -I <copy>` with a scrubbed environment (PATH, SYSTEMROOT, ANTHROPIC_API_KEY) and a
VARIANT_WALL_S wall cap. It reads the proposer's inputs as JSON on stdin ({snapshot, modes, windows, digest, n,
allow_restructure}) and writes a JSON list of Cards on stdout. An exception, a timeout or bad JSON skips it.
Both sides then run the same round composer on the bundle: quotes verified, L2 lint, twin race against the
placebo on the bundle's lost worlds. The line compares the top finalist's twin repair rate.
"""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from .. import contracts

VARIANT_WALL_S = 120     # GENERATOR card / TEAM-OPS §5: each variant call has a 120 s wall cap
BUNDLE = "bundle.json"


class BenchError(Exception):
    """The bench refuses its input; coach.py prints it and exits 2."""


def write_bundle(directory, round_label, champion, records, world_of):
    """Writes <directory>/bundle.json from TRAIN records only (raises on any other split)."""
    bad = sorted({w.get("split") for w in world_of.values()} - {"TRAIN"})
    if bad:
        raise BenchError(f"a bundle carries TRAIN records only, got splits {bad}")
    body = {"round": round_label, "champion": {"id": champion["id"], "prompt_hash": champion["prompt_hash"],
                                               "paragraphs": champion["paragraphs"]},
            "records": [r for r in records if r["req_id"] in world_of], "worlds": dict(world_of)}
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, BUNDLE), "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False, sort_keys=True)
    return os.path.join(directory, BUNDLE)


def load_bundle(directory):
    path = os.path.join(directory, BUNDLE)
    if not os.path.exists(path):
        raise BenchError(f"no {BUNDLE} in {directory}")
    with open(path, encoding="utf-8") as f:
        b = json.load(f)
    bad = sorted({w.get("split") for w in b["worlds"].values()} - {"TRAIN"})
    if bad:
        raise BenchError(f"bundle {directory} holds non-TRAIN worlds {bad}: refused")
    for r in b["records"]:
        contracts.validate("RunRecord", r)
    return b


def _round_no(directory):
    m = re.fullmatch(r"r(\d+)", os.path.basename(os.path.normpath(directory)))
    return int(m.group(1)) if m else None


def stale(directory, bundle):
    """None, or the newer sibling round whose champion differs from this bundle's."""
    n = _round_no(directory)
    if n is None:
        return None
    parent = os.path.dirname(os.path.abspath(os.path.normpath(directory)))
    newer = sorted((_round_no(d), d) for d in os.listdir(parent)
                   if (_round_no(d) or 0) > n and os.path.exists(os.path.join(parent, d, BUNDLE)))
    for _, d in reversed(newer):
        with open(os.path.join(parent, d, BUNDLE), encoding="utf-8") as f:
            ph = json.load(f)["champion"]["prompt_hash"]
        if ph != bundle["champion"]["prompt_hash"]:
            return d
    return None


def variant_dir(variants_dir, handle):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", handle or ""):
        raise BenchError(f"variant handle {handle!r}: lower-case letters, digits, - and _")
    d = os.path.join(variants_dir, handle)
    if not os.path.exists(os.path.join(d, "__main__.py")):
        raise BenchError(f"no variant at {d} (needs __main__.py)")
    return d


def run_variant(src, payload, *, wall_s=VARIANT_WALL_S, log=None):
    """The variant's Cards, or [] with a log event when it raises, overruns or prints no JSON list."""
    log = log if log is not None else []
    tmp = tempfile.mkdtemp(prefix="coach-variant-")
    try:
        dst = os.path.join(tmp, os.path.basename(os.path.normpath(src)))
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "ANTHROPIC_API_KEY") if k in os.environ}
        try:
            r = subprocess.run([sys.executable, "-I", dst], input=json.dumps(payload, ensure_ascii=False),
                               capture_output=True, text=True, encoding="utf-8", timeout=wall_s, cwd=tmp, env=env)
        except subprocess.TimeoutExpired:
            log.append({"event": "variant_skipped", "reason": f"timeout {wall_s} s"})
            return []
        if r.returncode != 0:
            log.append({"event": "variant_skipped", "reason": f"exit {r.returncode}: {r.stderr.strip()[-200:]}"})
            return []
        try:
            cards = json.loads(r.stdout)
            cards = cards.get("cards") if isinstance(cards, dict) else cards
            if not isinstance(cards, list):
                raise ValueError("not a list")
        except ValueError as e:
            log.append({"event": "variant_skipped", "reason": f"stdout is not a JSON card list ({e})"})
            return []
        good = [c for c in cards if contracts.is_valid("Card", c)]
        if len(good) < len(cards):
            log.append({"event": "cards_dropped", "count": len(cards) - len(good), "reason": "invalid Card"})
        return good
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def variant_propose(src, log, wall_s=VARIANT_WALL_S):
    """A propose() stand-in that hands the proposer's inputs to the variant subprocess."""
    def propose(snapshot, modes, windows, digest, n=8, *, allow_restructure=False, **_):
        return run_variant(src, {"snapshot": snapshot, "modes": modes, "windows": windows, "digest": digest,
                                 "n": n, "allow_restructure": allow_restructure}, wall_s=wall_s, log=log)
    return propose


def side(make_composer, propose, bundle, round_no=2):
    """One composer round on the bundle: -> {finalists, rejected, top, repair, placebo, n}."""
    comp = make_composer(propose)
    champ = {"id": bundle["champion"]["id"], "slot": "bench", "paragraphs": copy.deepcopy(bundle["champion"]["paragraphs"])}
    ph = comp.prompt_hash(champ["paragraphs"])
    comp._train[(ph, 0)] = ([copy.deepcopy(r) for r in bundle["records"]], copy.deepcopy(bundle["worlds"]))
    out = comp(champ, {"round": round_no, "keeps": 1, "skip_modes": []})
    top = out["finalists"][0]["card_id"] if out["finalists"] else None
    tw = ((out.get("screen") or {}).get(top) or {}).get("twin") or {}
    return {"finalists": len(out["finalists"]), "proposed": len(out["finalists"]) + len(out["rejected"]),
            "top": top, "repair": tw.get("repair"), "placebo": tw.get("placebo"), "n": tw.get("n", 0)}


def _fmt(name, s):
    if s["top"] is None:
        return f"{name} 0/{s['proposed']} finalists"
    return (f"{name} {s['finalists']}/{s['proposed']} finalists, top {s['top']} repair {s['repair']:.2f} "
            f"vs placebo {s['placebo']:.2f} (n {s['n']})")


def compare(handle, bundle, make_composer, src, *, vs_main=True, main_propose=None, wall_s=VARIANT_WALL_S):
    """-> (line, exit code). WIN/LOSE/TIE compares the top finalists' twin repair rates."""
    log = []
    v = side(make_composer, variant_propose(src, log, wall_s), bundle)
    parts = [f"bench variant {handle} on {bundle.get('round')}: " + _fmt("variant", v)]
    if log:
        parts.append("; ".join(f"{e['event']}: {e.get('reason')}" for e in log))
    rc = 0 if v["top"] is not None else 1
    if vs_main:
        m = side(make_composer, main_propose, bundle)
        parts.append(_fmt("main", m))
        a, b = v["repair"] if v["top"] else -1.0, m["repair"] if m["top"] else -1.0
        verdict = "WIN" if a > b else ("LOSE" if a < b else "TIE")
        d = (100.0 * (a - b)) if v["top"] and m["top"] else None
        parts.append(f"result {verdict}" + (f" ({d:+.1f} pp)" if d is not None else ""))
    return "; ".join(parts), rc
