"""B10 wall-clock driver: `coach.py run --world fake` with the fake platform slowed to the BENCHMARK-SPEC B10
placeholders (each E2E run takes U(lat_lo, lat_hi) s of real time, at most `conc` runs execute at once), then
`bench/run.py B10 --ledger <out>/ledger.jsonl --tau <pilot tau>` reads the ledger.

    python -I bench/b10_wallclock.py --out runs/b10-s1 --seed 1 --box 120 [--lat 60 120] [--conc 10] [--poll 5]

Only the bench side changes; the coach code runs as coach.py runs it (coach.loop.cli cmd_run, in one process since
the fake adapter keeps its state in memory). The driver adds:
  - SlowPlatform: a pass-through adapter whose start() books the run on a FIFO queue of `conc` servers
    (exec start = max(now, first free server), done = exec start + U(lat_lo, lat_hi)); poll() reports a run
    terminal only after its done time. The fake's own answers are unchanged.
  - real sleep and a `--poll` s poll interval for PlatformSim (the fake world's default is no sleep, 0 s polls);
  - the box: at its end the coach gets request_stop (the running gate halts without a verdict), as in rehearsal.
Writes into --out: loop/ (journal, prereg, pilot.json), ledger.jsonl (COACH_LEDGER), transcripts/, b10.json
(the queue's own log: runs, peak queue depth, busy share, the platform's pairs/min while the run lasted).
"""
import argparse
import datetime as _dt
import heapq
import json
import os
import random
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # -I drops cwd from sys.path


class SlowPlatform:
    """The fake adapter with B10 run latency and a `conc`-server FIFO queue (thread-safe: the speculation thread
    shares the platform with the gate)."""

    def __init__(self, adapter, *, lat=(60.0, 120.0), conc=10, seed=0, clock=time.monotonic):
        self._a, self.lat, self.conc, self.clock = adapter, lat, conc, clock
        self._rng, self._lock = random.Random(seed), threading.Lock()
        self._free = [0.0] * conc          # heap: when each server frees
        self.done_at, self.log = {}, []    # handle -> done time; one row per started run
        self.t0 = clock()
        self.run_case_calls = 0

    def start(self, slot, scenario_pid, inputs, adversary_model=None):
        h = self._a.start(slot, scenario_pid, inputs, adversary_model)
        with self._lock:
            now = self.clock()
            lat = self._rng.uniform(*self.lat)
            ex = max(now, heapq.heappop(self._free))
            done = ex + lat
            heapq.heappush(self._free, done)
            self.done_at[h] = done
            self.log.append({"t_req": round(now - self.t0, 3), "t_exec": round(ex - self.t0, 3),
                             "t_done": round(done - self.t0, 3), "lat": round(lat, 3),
                             "thread": threading.current_thread().name})
        return h

    def poll(self, slot, handles):
        rows = self._a.poll(slot, handles)
        now = self.clock()
        out = []
        for r in rows:
            d = self.done_at.get(r.get("handle"))
            if r.get("terminal") and d is not None and now < d:
                r = dict(r, terminal=False, result_state="running")
            out.append(r)
        return out

    def run_case(self, *a, **kw):
        self.run_case_calls += 1
        return self._a.run_case(*a, **kw)

    def __getattr__(self, name):
        return getattr(self._a, name)

    def summary(self):
        with self._lock:
            log = list(self.log)
        if not log:
            return {"runs": 0}
        span = max(r["t_done"] for r in log) - min(r["t_req"] for r in log)
        busy = sum(r["lat"] for r in log)
        waits = [r["t_exec"] - r["t_req"] for r in log]
        return {"runs": len(log), "span_s": round(span, 1), "busy_share": round(busy / (self.conc * span), 3)
                if span > 0 else None, "mean_lat_s": round(busy / len(log), 2),
                "queued_runs": sum(1 for w in waits if w > 0.001), "max_wait_s": round(max(waits), 1),
                "runs_by_thread": {t: sum(1 for r in log if r["thread"] == t) for t in sorted({r["thread"] for r in log})},
                "run_case_calls": self.run_case_calls}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bench/b10_wallclock.py")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=1, help="latency draws (the fake brain is deterministic)")
    ap.add_argument("--box", type=float, default=120.0, help="minutes until the coach gets request_stop")
    ap.add_argument("--lat", type=float, nargs=2, default=(60.0, 120.0), help="run latency U(lo, hi) seconds")
    ap.add_argument("--conc", type=int, default=10, help="runs the platform executes at once")
    ap.add_argument("--poll", type=float, default=5.0, help="PlatformSim poll interval, seconds (live: 5)")
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    os.environ["COACH_LEDGER"] = os.path.join(out, "ledger.jsonl")
    os.environ.setdefault("COACH_LLM", "stub")

    from coach.loop import cli, wiring

    t0 = time.monotonic()
    started = _dt.datetime.now().replace(microsecond=0)
    inner, label = wiring.build_adapter("fake")
    adapter = SlowPlatform(inner, lat=tuple(a.lat), conc=a.conc, seed=a.seed)
    label += f" + B10 SlowPlatform(U{a.lat[0]:g}-{a.lat[1]:g} s, {a.conc} concurrent, seed {a.seed})"
    print(f"b10: {label}; poll {a.poll:g} s; box {a.box:g} min from {started:%H:%M:%S}", flush=True)

    orig_env = wiring.build_env

    def build_env(world, ad, **kw):
        kw["sleep"] = time.sleep
        env = orig_env(world, ad, **kw)
        env["platform"]._sim.poll_s = a.poll   # transcripts.Recording -> PlatformSim
        return env
    wiring.build_env = build_env

    orig_install = cli.install_stop
    box = {}

    def install_stop(coach):
        orig_install(coach)
        box["coach"] = coach
        tm = threading.Timer(max(0.0, t0 + a.box * 60 - time.monotonic()), lambda: coach.request_stop("time box"))
        tm.daemon = True
        tm.start()
    cli.install_stop = install_stop

    state = os.path.join(out, "loop")
    run_args = cli.parser().parse_args(["run", "--world", "fake", "--state", state,
                                        "--until", f"+{max(1, int(a.box))}m"])
    rc = cli.cmd_run(run_args, adapter, label)
    coach = box.get("coach")
    pilot = json.load(open(os.path.join(state, "pilot.json"), encoding="utf-8"))
    summary = {"started": started.isoformat(), "box_min": a.box, "seed": a.seed, "lat": list(a.lat),
               "conc": a.conc, "poll_s": a.poll, "run_rc": rc, "minutes": round((time.monotonic() - t0) / 60, 2),
               "pilot": pilot, "stopped": coach.stopped if coach else None,
               "stop_reason": coach.stop_reason if coach else None,
               "verdicts": [{k: v.get(k) for k in ("decision", "reason", "pairs")} for v in
                            (coach.verdicts if coach else [])],
               "platform": adapter.summary()}
    with open(os.path.join(out, "b10.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print("b10: " + json.dumps({k: summary[k] for k in ("minutes", "stop_reason", "verdicts", "platform")}),
          flush=True)
    print(f"next: python -I bench/run.py B10 --ledger {os.path.join(out, 'ledger.jsonl')} --tau {pilot['tau']}",
          flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
