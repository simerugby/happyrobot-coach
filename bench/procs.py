"""Host-wide cap on live claude processes for bench runs (the host's RAM is the ceiling: SPIKE §3, ~225 MB each).

install(limit) wraps the two places a claude process is born:
  coach.sim.twin.converse    one CLI conversation holds 2 processes (seller + buyer) for its whole life
  coach.llm._run_process     one single-shot CLI call (tagger, proposer, rewrite) holds 1
Both draw from one budget, taken atomically per holder, so no conversation can sit on half its share.
Only the CLI backend is counted; stub and API calls pass straight through. limit: COACH_TWIN_PROCS (default 6).
"""
import functools
import os
import threading

DEFAULT_LIMIT = 6


class Budget:
    def __init__(self, limit):
        self.limit, self.used, self.peak = int(limit), 0, 0
        self.counts = {"conversations": 0, "calls": 0}   # CLI conversations and single-shot calls started
        self._cv = threading.Condition()

    def take(self, n):
        n = min(int(n), self.limit)
        with self._cv:
            while self.used + n > self.limit:
                self._cv.wait()
            self.used += n
            self.peak = max(self.peak, self.used)
            self.counts["conversations" if n == 2 else "calls"] += 1
        return n

    def give(self, n):
        with self._cv:
            self.used -= n
            self._cv.notify_all()


_STATE = {"budget": None}


def budget():
    return _STATE["budget"]


def install(limit=None):
    """Idempotent. -> the Budget."""
    if _STATE["budget"] is not None:
        return _STATE["budget"]
    limit = int(limit or os.environ.get("COACH_TWIN_PROCS", DEFAULT_LIMIT))
    b = Budget(limit)
    from coach import llm
    from coach.sim import twin
    from coach.sim.backends import CliBackend

    conv = twin.converse

    @functools.wraps(conv)
    def converse(backend, **kw):
        if not isinstance(backend, CliBackend):
            return conv(backend, **kw)
        n = b.take(2)
        try:
            return conv(backend, **kw)
        finally:
            b.give(n)

    run_process = llm._run_process

    @functools.wraps(run_process)
    def _run_process(*a, **kw):
        n = b.take(1)
        try:
            return run_process(*a, **kw)
        finally:
            b.give(n)

    twin.converse, llm._run_process = converse, _run_process
    _STATE["budget"] = b
    return b
