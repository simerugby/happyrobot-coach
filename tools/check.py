"""One command for the coach's checks: a fast tier on every change, a slow tier (simulations) in the background.

Control header (factory-loops §0 L2)
  tier: T0 (local check; nothing leaves the machine)
  incident class: a change lands with a lint error or a red test because the full suite was too slow to run
  expected block rate: 0 on a green tree; fast fails only on a ruff/oxlint finding or a red fast test
  model-assumption: none (no model calls)

CLI (from the repo root):
  python -I tools/check.py fast   ruff + oxlint (only if TypeScript is tracked) + the fast tests, foreground
  python -I tools/check.py slow   the slow tests in a detached background process; returns at once
  python -I tools/check.py all    fast, then slow in the background (slow only if fast is green)
  --fg            run the slow tier in the foreground instead (all: fast + slow = the full suite)
  --durations N   print the N slowest tests of the tiers run in the foreground
  --jobs N        worker processes per tier (default 4); tests of one class share a worker
  --out DIR       slow-tier log and done file, `fast-times.json`, `slow-times.json` (default runs/check; $COACH_CHECK_DIR)
Tiers: `tools/check_tiers.json` lists the slow tests by test-id prefix (module, class or method), each with its
measured seconds; every other discovered test is fast. A prefix that matches no test is an error, so the two tiers
always add up to the discovered suite. Background slow tier: `<out>/slow-<stamp>.log`, then one line in
`<out>/slow.done` (removed at launch): `slow PASS|FAIL exit=<n> tests=<n> failures=<n> errors=<n> skipped=<n>
wall=<s>s log=<path> at=<iso>`. Wait for it with `until [ -f runs/check/slow.done ]; do sleep 5; done`.
Exit 0 pass, 1 fail, 2 usage. Last line of a failure: `next: <exact action>`.
"""
import argparse
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIERS = os.path.join(ROOT, "tools", "check_tiers.json")
FAST_BUDGET_S = 30.0  # Simeón's decision 2026-11-28 01:45 (NIGHT-PLAN.md): fast tier under 30 s
OXLINT = "oxlint@1.93.0"  # npm, published 2026-11-09 (`npm view oxlint time`); config `.oxlintrc.json`
# Fast-tier worker processes. 4 measured 2026-11-28 on the 16-CPU host under other lanes' load: 8 workers hit
# "paging file is too small" / MemoryError in 30 tests, 4 workers added no failure over the serial run.
DEFAULT_JOBS = min(4, os.cpu_count() or 1)
TS_GLOBS = ("*.ts", "*.tsx", "*.mts", "*.cts")


def load_tiers(path=TIERS):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["slow"]


def flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from flatten(t)
        else:
            yield t


def discover():
    """Every test the suite discovers, in discovery order (import failures appear as tests and land in fast)."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    return list(flatten(unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"), top_level_dir=ROOT)))


def matches(test_id, prefix):
    return test_id == prefix or test_id.startswith(prefix + ".")


def split(ids, slow_prefixes):
    """(fast ids, slow ids, stale prefixes): a slow prefix matching no id is stale."""
    slow = [i for i in ids if any(matches(i, p) for p in slow_prefixes)]
    slow_set = set(slow)
    stale = [p for p in slow_prefixes if not any(matches(i, p) for i in ids)]
    return [i for i in ids if i not in slow_set], slow, stale


class _Timed(unittest.TextTestResult):
    times = {}

    def startTest(self, test):
        self._t0 = time.perf_counter()
        super().startTest(test)

    def stopTest(self, test):
        self.times[test.id()] = time.perf_counter() - self._t0
        super().stopTest(test)


def run_tests(tests, label, durations=0, stream=None):
    stream = stream or sys.stderr
    t0 = time.perf_counter()
    _Timed.times = {}
    result = unittest.TextTestRunner(stream=stream, resultclass=_Timed, verbosity=1).run(unittest.TestSuite(tests))
    wall = time.perf_counter() - t0
    for tid, s in sorted(_Timed.times.items(), key=lambda kv: -kv[1])[:durations]:
        print(f"  {s:7.2f}s  {tid}", file=stream)
    summary = {"tests": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
               "skipped": len(result.skipped), "wall": round(wall, 1), "ok": result.wasSuccessful()}
    print(f"{label}: {'PASS' if summary['ok'] else 'FAIL'} tests={summary['tests']} failures={summary['failures']} "
          f"errors={summary['errors']} skipped={summary['skipped']} wall={summary['wall']}s", file=stream)
    return summary


def load_ids(ids):
    """Tests from ids; a module that fails to import becomes one erroring test, as discovery reports it."""
    pre = "unittest.loader._FailedTest."
    out = []
    for name in dict.fromkeys(i[len(pre):] if i.startswith(pre) else i for i in ids):
        try:
            out.extend(flatten(unittest.defaultTestLoader.loadTestsFromName(name)))
        except Exception as e:  # any import-time error is a test error, never a crashed worker
            def failed(err=e):
                raise err
            out.append(unittest.FunctionTestCase(failed, description=f"import {name}"))
    return out


def shards(ids, jobs, times=None):
    """Spread ids over jobs by test class (a class never splits): longest-first by last recorded seconds
    (`times`, {id: s}); a test with no record weighs the median record (0.05 s with none)."""
    times = times or {}
    known = sorted(times.values())
    default = known[len(known) // 2] if known else 0.05
    by_cls = {}
    for i in ids:
        by_cls.setdefault(i.rsplit(".", 1)[0], []).append(i)
    out = [[0.0, []] for _ in range(max(1, min(jobs, len(by_cls))))]
    for group in sorted(by_cls.values(), key=lambda g: -sum(times.get(i, default) for i in g)):
        slot = min(out, key=lambda o: o[0])
        slot[0] += sum(times.get(i, default) for i in group)
        slot[1].extend(group)
    return [o[1] for o in out if o[1]]


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def run_parallel(ids, label, jobs, durations=0, times_path=None):
    """Run ids in `jobs` worker processes (`check.py _worker`); same summary as run_tests. Per-test seconds are
    saved to times_path and balance the next run's shards."""
    t0 = time.perf_counter()
    procs = []
    # Windows: no console window and their own process group, so a stray console Ctrl+C never kills a worker
    # (measured 2026-11-28: all 4 slow workers under the detached slow tier exited 0xC000013A after 18 s).
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {}
    with tempfile.TemporaryDirectory() as d:
        try:
            for n, shard in enumerate(shards(ids, jobs, _read_json(times_path, {}) if times_path else {})):
                path = os.path.join(d, f"shard{n}.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(shard, f)
                procs.append(subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "_worker", path],
                                              cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                              stdin=subprocess.DEVNULL, **kw))
            outs = [p.communicate() for p in procs]
        except BaseException:  # interrupted (Ctrl+C in the parent): no orphan workers
            for p in procs:
                p.kill()
            raise
    total = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0, "ok": True}
    times = {}
    for p, (out, err) in zip(procs, outs):
        try:
            res = json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):  # the worker died before its summary line
            res = {"tests": 0, "failures": 0, "errors": 1, "skipped": 0, "ok": False, "times": {}}
            print(f"{label}: a worker died (exit {p.returncode}), its stderr follows; "
                  f"next: python -I tools/check.py {label} --jobs 1", file=sys.stderr)
        if not res["ok"] or p.returncode not in (0, 1):
            sys.stderr.write(err)
            res["ok"] = False
        for k in ("tests", "failures", "errors", "skipped"):
            total[k] += res[k]
        total["ok"] = total["ok"] and res["ok"]
        times.update(res["times"])
    total["wall"] = round(time.perf_counter() - t0, 1)
    if times_path and times:
        os.makedirs(os.path.dirname(times_path), exist_ok=True)
        with open(times_path, "w", encoding="utf-8") as f:
            json.dump(times, f, indent=0, sort_keys=True)
    for tid, s in sorted(times.items(), key=lambda kv: -kv[1])[:durations]:
        print(f"  {s:7.2f}s  {tid}", file=sys.stderr)
    print(f"{label}: {'PASS' if total['ok'] else 'FAIL'} tests={total['tests']} failures={total['failures']} "
          f"errors={total['errors']} skipped={total['skipped']} wall={total['wall']}s jobs={len(procs)}",
          file=sys.stderr)
    return total


def worker(ids_path):
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    with open(ids_path, encoding="utf-8") as f:
        tests = load_ids(json.load(f))
    s = run_tests(tests, "worker")
    s["times"] = {k: round(v, 3) for k, v in _Timed.times.items()}
    print(json.dumps(s))
    return 0 if s["ok"] else 1


def ts_files(root=ROOT):
    """Tracked TypeScript files (git ls-files); outside a git checkout, a filesystem glob."""
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-z", "--", *TS_GLOBS, *("**/" + g for g in TS_GLOBS)],
                             capture_output=True, text=True, check=True).stdout
        return sorted({p for p in out.split("\0") if p})
    except (OSError, subprocess.CalledProcessError):
        found = set()
        for g in TS_GLOBS:
            found.update(os.path.relpath(p, root) for p in glob.glob(os.path.join(root, "**", g), recursive=True)
                         if "node_modules" not in p)
        return sorted(found)


def oxlint_cmd(files, root=ROOT):
    npx = shutil.which("npx") or "npx"
    return [npx, "--yes", OXLINT, "-c", os.path.join(root, ".oxlintrc.json"), *files]


def lint(root=ROOT):
    """ruff on the Python tree, oxlint on tracked TypeScript; returns the failure lines (empty = clean)."""
    fails = []
    ruff = shutil.which("ruff")
    if not ruff:
        return ["ruff not found; next: python -m pip install ruff"]
    r = subprocess.run([ruff, "check", "--quiet", root], cwd=root, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stdout + r.stderr)
        fails.append(f"ruff: findings above; next: ruff check {root} (or ruff check --fix for the [*] ones)")
    else:
        print("ruff: PASS")
    files = ts_files(root)
    if not files:
        print("oxlint: SKIP (no TypeScript tracked)")
    else:
        o = subprocess.run(oxlint_cmd(files, root), cwd=root, capture_output=True, text=True)
        if o.returncode != 0:
            sys.stderr.write(o.stdout + o.stderr)
            fails.append(f"oxlint: findings above; next: npx --yes {OXLINT} -c .oxlintrc.json <files>")
        else:
            print(f"oxlint: PASS ({len(files)} files)")
    return fails


def fast(durations=0, jobs=None, out_dir=None):
    out_dir = out_dir or os.path.join(ROOT, "runs", "check")
    jobs = jobs or DEFAULT_JOBS
    t0 = time.perf_counter()
    fails = lint()
    tests = discover()
    f_ids, s_ids, stale = split([t.id() for t in tests], load_tiers())
    if stale:
        print("tiers: stale slow prefixes " + ", ".join(stale) +
              "; next: remove them from tools/check_tiers.json", file=sys.stderr)
        return 1
    if not os.path.isdir(os.path.join(ROOT, "assets", "buyers", "populations")):
        print("fast: held-out data absent (fresh clone), its tests will error; "
              "next: python -I tools/holdout.py regen", file=sys.stderr)
    summary = run_parallel(f_ids, "fast", jobs, durations, os.path.join(out_dir, "fast-times.json"))
    wall = time.perf_counter() - t0
    print(f"fast: wall {wall:.1f}s (budget {FAST_BUDGET_S:.0f}s); suite {len(tests)} = fast {len(f_ids)} + slow {len(s_ids)}")
    if wall > FAST_BUDGET_S:
        print("fast: OVER BUDGET; next: python -I tools/check.py fast --durations 10, then move the slowest "
              "into tools/check_tiers.json")
    if not summary["ok"]:
        fails.append("fast tests: FAIL; next: python -I -m unittest <failing test id> from the repo root")
    for line in fails:
        print(line, file=sys.stderr)
    return 1 if fails else 0


def slow_fg(durations=0, done_path=None, log_path=None, stream=None, jobs=1, out_dir=None):
    """The slow tier; jobs > 1 spreads its classes over worker processes. Always writes the done line."""
    line, code = "slow FAIL exit=1 crashed", 1
    try:
        tests = discover()
        f_ids, s_ids, stale = split([t.id() for t in tests], load_tiers())
        if stale:
            line = "slow FAIL exit=1 stale=" + ",".join(stale)
            print(line + "; next: remove them from tools/check_tiers.json", file=sys.stderr)
        else:
            if jobs > 1:
                times = os.path.join(out_dir or os.path.join(ROOT, "runs", "check"), "slow-times.json")
                summary = run_parallel(s_ids, "slow", jobs, durations, times)
            else:
                keep = set(s_ids)
                summary = run_tests([t for t in tests if t.id() in keep], "slow", durations, stream)
            code = 0 if summary["ok"] else 1
            line = (f"slow {'PASS' if code == 0 else 'FAIL'} exit={code} tests={summary['tests']} "
                    f"failures={summary['failures']} errors={summary['errors']} skipped={summary['skipped']} "
                    f"wall={summary['wall']}s")
    finally:  # a crash still ends the wait: the done line says `crashed`
        if done_path:
            stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            with open(done_path, "w", encoding="utf-8") as f:
                f.write(f"{line} log={log_path} at={stamp}\n")
    return code


def launch_background(argv, out_dir, name="slow"):
    """Start argv detached with its output in <out_dir>/<name>-<stamp>.log; returns (pid, log, done)."""
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log = os.path.join(out_dir, f"{name}-{stamp}.log")
    done = os.path.join(out_dir, f"{name}.done")
    if os.path.exists(done):
        os.remove(done)
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kw["start_new_session"] = True
    with open(log, "w", encoding="utf-8") as lf:
        p = subprocess.Popen([*argv, "--done", done, "--log", log], cwd=ROOT, stdout=lf, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, close_fds=True, **kw)
    return p.pid, log, done


def slow_bg(out_dir, durations=0, jobs=1):
    argv = [sys.executable, "-I", os.path.abspath(__file__), "slow", "--fg", "--durations", str(durations),
            "--jobs", str(jobs), "--out", out_dir]
    pid, log, done = launch_background(argv, out_dir)
    print(f"slow: started in background pid={pid}\n  log  {log}\n  done {done} (one line when it ends)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools/check.py", description=__doc__.split("\n")[0])
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["_worker"] and len(argv) == 2:  # internal: one fast-tier shard
        return worker(argv[1])
    ap.add_argument("tier", choices=["fast", "slow", "all"])
    ap.add_argument("--fg", action="store_true", help="run the slow tier in the foreground")
    ap.add_argument("--durations", type=int, default=0, metavar="N")
    ap.add_argument("--jobs", type=int, default=DEFAULT_JOBS, help="worker processes per tier")
    ap.add_argument("--out", default=os.environ.get("COACH_CHECK_DIR") or os.path.join(ROOT, "runs", "check"))
    ap.add_argument("--done", help=argparse.SUPPRESS)  # set by the background launcher
    ap.add_argument("--log", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    os.chdir(ROOT)
    if a.tier in ("fast", "all"):
        code = fast(a.durations, a.jobs, a.out)
        if a.tier == "fast" or code:
            return code
    if a.fg:
        return slow_fg(a.durations, a.done, a.log, jobs=a.jobs, out_dir=a.out)
    return slow_bg(a.out, a.durations, a.jobs)


if __name__ == "__main__":
    sys.exit(main())
