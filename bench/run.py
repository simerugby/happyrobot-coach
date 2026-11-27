"""Run one BENCHMARK-SPEC test and append its line to bench/results.tsv.

    python -I bench/run.py <ID> [--dry] [--out PATH] [--seed N] [--ledger PATH] [--tau X] [--final PROMPT.md]

--dry runs the same code on coach.stubs (StubSimulator, StubAdapter, StubLLM) with small samples and
writes to bench/results.dry.tsv unless --out is given; thresholds never change. A lane that has not
merged yet gives NOT RUN, never PASS. Exit: 0 PASS (or any completed --dry), 1 FAIL or a crash, 2 NOT RUN
or an unknown ID.
"""
import argparse
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # -I drops cwd from sys.path

from bench import results, suite  # noqa: E402

# Frozen thresholds, one row per BENCHMARK-SPEC test (B03 is run as a and b). A failure fixes the unit.
REGISTRY = {
    "B01": {"fn": "b01", "threshold": "0 schema violations both modes; 11/11 R20 traps tested"},
    "B02": {"fn": "b02", "threshold": "Haiku <=2/10 pairs out of order; Sonnet tau>=0.6; greedy below-floor closes 100% flagged"},
    "B03a": {"fn": "b03a", "threshold": "simulated A/A false keeps <=1.0% at rho 0.3 and 0.5, n_max 120"},
    "B03b": {"fn": "b03b", "threshold": "twin-resampled A/A false keeps <=1.5% (1000 gates)"},
    "B04": {"fn": "b04", "threshold": "+20 kept >=80%; -10 kept 0/4000; S06 false keep 1.2+-0.7pp; +20 mean pairs 56.8+-15%"},
    "B05": {"fn": "b05", "threshold": "arch -30 rejected >=90%; 1 violation rejects 100%; swap trips 100%; median within +-5pp"},
    "B06": {"fn": "b06", "threshold": "10/10 seeded defects refused with expected reason; 0 ship"},
    "B07": {"fn": "b07", "threshold": "planted defect top mode >=4/5 runs; 10/10 fabricated quotes rejected; tags 100% valid"},
    "B08": {"fn": "b08", "threshold": ">=2/3 defects: fix-placebo >=0.3 and sham-placebo inside A/A band"},
    "B09": {"fn": "b09", "threshold": "100% fields; cites resolve verbatim; chain verifies, tamper fails; CHANGELOG + feed complete"},
    "B10": {"fn": "b10", "threshold": "decisions/h >=90% of tau*60/mean pairs; 8-card race <=12 min"},
    "B11": {"fn": "b11", "threshold": "<=$2.00 per iteration; day projection <=$60"},
    "B12": {"fn": "b12", "threshold": "5 SIGTERMs: 0 duplicate mutating requests; verdicts equal uninterrupted run"},
    "B13": {"fn": "b13", "threshold": "fresh clone: doctor + probe --check <=15 min; chain <=30 min operator time"},
    "B14": {"fn": "b14", "threshold": "BLIND lift >=9pp CI excl 0; median lower; >=1 auto rollback; no kept edit < -band; gap <=2x band; freeze in box"},
    "B15": {"fn": "b15", "threshold": "twin-vs-platform Spearman of v0 per-archetype close >=0.5"},
}


def _fmt(v):
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def status_of(checks):
    vals = [ok for _name, ok in checks]
    if any(v is False for v in vals):
        return "FAIL"
    if not vals or any(v is None for v in vals):
        return "NOT RUN"
    return "PASS"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bench/run.py")
    ap.add_argument("id")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--ledger")
    ap.add_argument("--tau", type=float)
    ap.add_argument("--final")
    ap.add_argument("--disable-lane", action="append", default=[])
    a = ap.parse_args(argv)
    row = REGISTRY.get(a.id)
    if row is None:
        print(f"unknown benchmark {a.id!r}; known: {' '.join(REGISTRY)}")
        return 2
    out = a.out or os.path.join(ROOT, "bench", "results.dry.tsv" if a.dry else "results.tsv")
    ctx = suite.Ctx(dry=a.dry, seed=a.seed, ledger=a.ledger, disabled=a.disable_lane, tau=a.tau, final=a.final)
    crashed = False
    try:
        measured, checks = getattr(suite, row["fn"])(ctx)
        status = status_of(checks)
        text = " ".join(f"{k}={_fmt(v)}" for k, v in measured.items())
        failed = [n for n, ok in checks if ok is False]
        if failed:
            text += " | failed: " + "; ".join(failed)
    except suite.LaneMissing as e:
        status, text = "NOT RUN", f"needs {e}"
    except Exception as e:  # a crash is a FAIL with its cause, never a silent pass
        crashed, status, text = True, "FAIL", f"error {type(e).__name__}: {e}"
        traceback.print_exc()
    if a.dry:
        text = "dry " + text
    line = results.append(out, a.id, results.git_sha(ROOT), text, row["threshold"], status)
    print("\t".join(line))
    if crashed:
        return 1
    if a.dry:
        return 0
    return {"PASS": 0, "FAIL": 1, "NOT RUN": 2}[status]


if __name__ == "__main__":
    sys.exit(main())
