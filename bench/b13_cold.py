"""B13 cold start, end to end: a fresh clone in a second path, the README's Quick start commands verbatim, then the
chain probe -> pilot -> panel -> A/A -> iteration 1 -> verdict at B10 latency, timed from log timestamps.

    python -I bench/b13_cold.py [--store DIR] [--work DIR] [--until-min N] [--lat-min 60] [--lat-max 120]
                                [--out bench/results.tsv]

The stopwatch is replaced by timestamps: every command's start/end (steps.jsonl, written by this script) and the
ledger's own `ts` per line (PREREG, AA, CANDIDATE, VERDICT). Operator time = first VERDICT ts - probe start: the
operator types probe, init, run --check, run and waits; the waits are what B13 bounds.
Part A follows only the README (Quick start block, parsed from the clone). If a README step fails, the row records
it, and part B adds the one step the failure names (`tools/holdout.py regen`, held-out data) to time the chain.
B10 latency comes from bench/b13_latency.py (60-120 s per fake run, PlatformSim at 10 concurrent, 5 s polls).
Logs land in bench/b13/<stamp>/ (steps.jsonl, per-step output, ledger.jsonl, pilot.json, latency.jsonl).
Exit 0 PASS, 1 FAIL, 2 NOT RUN.
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from bench import results  # noqa: E402

THRESHOLD = "fresh clone: doctor + probe --check <=15 min; chain <=30 min operator time"
STORE = os.path.normpath(os.path.join(ROOT, "..", "..", "..", "..", "local", "happyrobot-holdout"))


def utc(ts=None):
    return dt.datetime.fromtimestamp(ts if ts is not None else time.time(), dt.timezone.utc)


def readme_steps(clone):
    with open(os.path.join(clone, "README.md"), encoding="utf-8") as f:
        text = f.read()
    block = text.split("## Quick start", 1)[1].split("```", 2)[1]
    return [line.split("#", 1)[0].split() for line in block.splitlines() if line.strip().startswith("python")]


class Steps:
    def __init__(self, logdir, clone):
        self.logdir, self.clone, self.rows = logdir, clone, []

    def run(self, name, argv, env=None, timeout=900):
        t0 = time.time()
        out = os.path.join(self.logdir, f"{len(self.rows):02d}-{name}.txt")
        with open(out, "w", encoding="utf-8") as f:
            try:
                rc = subprocess.run(argv, cwd=self.clone, stdout=f, stderr=subprocess.STDOUT, timeout=timeout,
                                    env=env).returncode
            except subprocess.TimeoutExpired:
                rc = "timeout"
        row = {"step": name, "argv": argv, "start": utc(t0).isoformat(), "end": utc().isoformat(),
               "seconds": round(time.time() - t0, 2), "rc": rc, "output": os.path.relpath(out, ROOT)}
        self.rows.append(row)
        with open(os.path.join(self.logdir, "steps.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(f"[b13] {name}: rc={rc} {row['seconds']}s -> {row['output']}", flush=True)
        return row


def tail(path, n=3):
    with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as f:
        lines = [x.rstrip() for x in f if x.strip()]
    return " / ".join(lines[-n:])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bench/b13_cold.py")
    ap.add_argument("--store", default=os.environ.get("COACH_HOLDOUT") or STORE)
    ap.add_argument("--work", default=tempfile.gettempdir())
    ap.add_argument("--until-min", type=int, default=120)
    ap.add_argument("--lat-min", type=float, default=60.0)
    ap.add_argument("--lat-max", type=float, default=120.0)
    ap.add_argument("--out", default=os.path.join(ROOT, "bench", "results.tsv"))
    a = ap.parse_args(argv)
    a.argv = argv
    stamp = utc().strftime("%Y%m%dT%H%M%SZ")
    logdir = os.path.join(ROOT, "bench", "b13", stamp)
    os.makedirs(logdir)
    work = tempfile.mkdtemp(prefix="coach-cold-", dir=a.work)
    clone = os.path.join(work, "c")
    py = [sys.executable, "-I"]
    st = Steps(logdir, work)
    st.run("clone", ["git", "clone", "-q", ROOT, clone], timeout=600)
    st.clone = clone
    m, checks = {"log": os.path.relpath(logdir, ROOT).replace("\\", "/")}, []
    if st.rows[-1]["rc"] != 0:
        m["clone"] = "failed"
        return finish(a, m, [("fresh clone", False)])
    # ---- part A: the README alone
    cmds = readme_steps(clone)
    names = [c[3] + ("-check" if "--check" in c else "") for c in cmds]
    doctor, probe = (st.run(names[i], py + cmds[i][2:]) for i in (0, 1))
    cold_s = (dt.datetime.fromisoformat(probe["end"]) - dt.datetime.fromisoformat(st.rows[0]["start"])).total_seconds()
    m.update(clone_doctor_probe_rcs=[st.rows[0]["rc"], doctor["rc"], probe["rc"]], cold_minutes=round(cold_s / 60, 2))
    checks += [("doctor + probe --check pass on a fresh clone (README only)", doctor["rc"] == 0 == probe["rc"]),
               ("clone -> doctor -> probe <= 15 min", cold_s <= 900)]
    init_a = st.run("readme-" + names[2], py + cmds[2][2:])
    readme_ok = init_a["rc"] == 0
    m["readme_only_init_rc"] = init_a["rc"]
    if not readme_ok:
        m["readme_only_init_err"] = tail(init_a["output"], 1)[-110:]
    checks.append(("chain runs from the README alone (init on a fresh clone)", readme_ok))
    # ---- part B: the chain at B10 latency (regen added only if the README step failed)
    if not readme_ok:
        rg = st.run("holdout-regen-not-in-readme",py + ["tools/holdout.py", "regen", "--store", a.store])
        m["added_step"] = f"tools/holdout.py regen rc={rg['rc']}"
        if rg["rc"] != 0:
            checks.append(("chain <= 30 min operator time at B10 latency", None))
            return finish(a, m, checks)
        init_b = st.run(names[2], py + cmds[2][2:])
        if init_b["rc"] != 0:
            checks.append(("init after regen", False))
            return finish(a, m, checks)
    st.run(names[3], py + cmds[3][2:])
    env = dict(os.environ, B13_LAT_MIN=str(a.lat_min), B13_LAT_MAX=str(a.lat_max),
               B13_LAT_LOG=os.path.join(logdir, "latency.jsonl"))
    run_args = ["run", "--world", "fake", "--until", f"+{a.until_min}m", "--rounds", "1"]
    run = st.run("run-B10-latency", py + [os.path.join(ROOT, "bench", "b13_latency.py"), clone] + run_args, env=env,
                 timeout=a.until_min * 60 + 900)
    for f in ("runs/ledger.jsonl", "runs/loop/pilot.json"):
        if os.path.exists(os.path.join(clone, f)):
            shutil.copy(os.path.join(clone, f), logdir)
    recs = []
    if os.path.exists(os.path.join(logdir, "ledger.jsonl")):
        with open(os.path.join(logdir, "ledger.jsonl"), encoding="utf-8") as f:
            recs = [json.loads(x) for x in f if x.strip()]
    t_probe = dt.datetime.fromisoformat(probe["start"])

    def at(kind):
        r = next((r for r in recs if r["kind"] == kind), None)
        return None if r is None else round((dt.datetime.fromisoformat(r["ts"].replace("Z", "+00:00")) - t_probe)
                                            .total_seconds() / 60, 2)
    with open(os.path.join(ROOT, run["output"]), encoding="utf-8", errors="replace") as f:
        out = f.read()
    for key in ("pilot", "tau", "aa", "verdict", "run"):
        mm = re.search(rf"^{key}[: ].*$", out, re.M)
        if mm:
            m[f"line_{key}"] = mm.group(0)[:140]
    lat = []
    if os.path.exists(env["B13_LAT_LOG"]):
        with open(env["B13_LAT_LOG"], encoding="utf-8") as f:
            lat = [json.loads(x)["observed_s"] for x in f if x.strip()]
    m.update(run_rc=run["rc"], latency=f"U({a.lat_min:g},{a.lat_max:g})s x10 concurrent, {len(lat)} platform runs, "
             f"observed median {sorted(lat)[len(lat) // 2] if lat else 'n/a'}s",
             minutes_from_probe_start={k: at(k) for k in ("PREREG", "AA", "CANDIDATE", "VERDICT")})
    v = at("VERDICT")
    m["chain_operator_minutes"] = v if v is not None else f"no VERDICT (run {run['seconds'] / 60:.1f} min)"
    checks.append(("chain <= 30 min operator time at B10 latency", None if v is None and run["rc"] != 0 and
                   run["seconds"] < 1800 else (v is not None and v <= 30)))
    shutil.rmtree(work, ignore_errors=True)
    return finish(a, m, checks)


def finish(a, m, checks):
    vals = [ok for _n, ok in checks]
    status = "FAIL" if any(v is False for v in vals) else ("NOT RUN" if any(v is None for v in vals) else "PASS")
    failed = [n for n, ok in checks if ok is False]
    text = " ".join(f"{k}={json.dumps(v) if isinstance(v, (dict, list)) else v}" for k, v in m.items())
    text += " cmd=python -I bench/b13_cold.py " + " ".join(sys.argv[1:] if a.argv is None else a.argv)
    if failed:
        text += " | failed: " + "; ".join(failed)
    line = results.append(a.out, "B13", results.git_sha(ROOT), text, THRESHOLD, status)
    print("\t".join(line))
    return {"PASS": 0, "FAIL": 1, "NOT RUN": 2}[status]


if __name__ == "__main__":
    sys.exit(main())
