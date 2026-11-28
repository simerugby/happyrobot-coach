"""B13 latency shim: run `coach.py <args>` from a clone with the fake's E2E runs taking B10 wall-clock latency.

    python -I bench/b13_latency.py <clone> <coach.py args...>
    env B13_LAT_MIN / B13_LAT_MAX (seconds, default 60 / 120), B13_LAT_LOG (jsonl, one line per finished run)

BENCHMARK-SPEC B10: "the fake with 60-120 s run latency and 10 concurrent". The fake world normally finishes a run
after 2 polls with no sleep; here a run is terminal only once U(min, max) wall seconds (seeded by the run id) have
passed since its first poll (PlatformSim polls right after start), and PlatformSim polls every 5 s with a real
sleep (the live setting in coach/loop/wiring.py). Concurrency stays PLATFORM_CONCURRENCY (10). Nothing in the
clone is edited: the patch lives in this process only. Bench code, not a coach change.
"""
import json
import os
import random
import runpy
import sys
import threading
import time


def main():
    clone, args = os.path.abspath(sys.argv[1]), sys.argv[2:]
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
    sys.path.insert(0, clone)
    os.chdir(clone)
    lo, hi = float(os.environ.get("B13_LAT_MIN", "60")), float(os.environ.get("B13_LAT_MAX", "120"))
    log_path = os.environ.get("B13_LAT_LOG")
    lock = threading.Lock()

    from assets.fake_hr import fake as F
    from coach.sim import platform as P

    first, logged = {}, set()
    orig_view = F.FakeHappyRobot._e2e_view

    def view(self, er):
        if self.e2e_latency_polls >= 10 ** 9:     # the shim's held run: keep its own behaviour
            return orig_view(self, er)
        rid = er["id"]
        now = time.monotonic()
        t0 = first.setdefault(rid, now)
        lat = random.Random(f"b13:{rid}").uniform(lo, hi)
        done = now - t0 >= lat
        saved = self.e2e_latency_polls
        self.e2e_latency_polls = -1 if done else 10 ** 9
        try:
            out = orig_view(self, er)
        finally:
            self.e2e_latency_polls = saved
        if done and log_path and rid not in logged:
            logged.add(rid)
            with lock, open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"run": rid, "latency_s": round(lat, 2), "observed_s": round(now - t0, 2),
                                    "t_done": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
        return out

    F.FakeHappyRobot._e2e_view = view

    orig_init = P.PlatformSim.__init__

    def init(self, adapter, **kw):
        kw["sleep"], kw["poll_s"] = time.sleep, 5.0
        kw.pop("max_polls", None)
        orig_init(self, adapter, **kw)

    P.PlatformSim.__init__ = init
    sys.argv = [os.path.join(clone, "coach.py")] + args
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    main()
