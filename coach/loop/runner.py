"""Batch runner: pair specs -> scored Pairs on one Simulator.

- A pair whose run comes back env_error is re-queued once (attempt 1, fresh req ids) and never counted;
  a second failure drops it into `dropped` (a run failure the gate's guard sees).
- A 429/5xx storm (RateLimited / Transient raised by the simulator) pauses and resumes the undelivered
  requests: no pair, failure, re-queue or strike is counted for it. RateLimited waits its retry_after;
  Transient backs off 1, 2, 4 ... s, capped at 60 s (S07 §6: at most one ramp step per minute).
"""
from .. import contracts
from . import scheduler

BACKOFF_CAP_S = 60.0


class Stopped(Exception):
    """A stop was requested during a storm pause; the batch is abandoned before anything is counted."""


class PairRunner:
    def __init__(self, sim, score, *, sleep, on_env=None, should_stop=None):
        self.sim, self.score, self.sleep = sim, score, sleep
        self.on_env = on_env or (lambda ev: None)
        self.should_stop = should_stop or (lambda: False)

    def _run_all(self, reqs):
        """Every request's RunRecord, pausing through storms. Delivered records are never re-run."""
        got, transient_n, in_storm, pauses = {}, 0, False, []
        while True:
            todo = [r for r in reqs if r["req_id"] not in got]
            if not todo:
                break
            try:
                self.sim.run(todo, lambda rec: got.__setitem__(rec["req_id"], rec))
            except contracts.RateLimited as e:
                wait = float(e.retry_after)
            except contracts.Transient:
                wait = min(BACKOFF_CAP_S, 2.0 ** transient_n)
                transient_n += 1
            else:
                continue
            if not in_storm:
                in_storm = True
                self.on_env({"event": "storm_start", "engine": self.sim.name})
            if self.should_stop():
                raise Stopped()
            pauses.append(wait)
            self.sleep(wait)
        if in_storm:
            self.on_env({"event": "storm_end", "engine": self.sim.name, "pauses": pauses})
        return got, pauses

    def run_batch(self, specs, champion_arm, candidate_arm, engine, gate_id):
        reqs, by_spec = [], []
        for s in specs:
            pair = scheduler.requests(s, champion_arm, candidate_arm, engine, gate_id)
            reqs += pair
            by_spec.append((s, pair))
        got, pauses = self._run_all(reqs)
        pairs, requeue, dropped, failed, ok_idx = [], [], [], [], []
        for s, pair in by_spec:
            recs = {r["arm"]["arm"]: got[r["req_id"]] for r in pair}
            ch, ca = recs[champion_arm["arm"]], recs[candidate_arm["arm"]]
            if ch["status"] != "ok" or ca["status"] != "ok":
                if s["attempt"] == 0:
                    requeue.append(dict(s, attempt=1))
                else:
                    dropped.append(s)
                    failed.append(self._pair(s, pair, ch, ca))
                continue
            pairs.append(self._pair(s, pair, ch, ca))
            ok_idx.append(s["idx"])
        return {"pairs": pairs, "requeue": requeue, "dropped": dropped, "pauses": pauses,
                "records": got, "failed": failed, "ok_idx": ok_idx}

    def _outcome(self, rec):
        """A scored arm, or for an env_error arm the failed Outcome (sold None, ambiguous) the gate reads as a
        run failure (REVIEW-FINDINGS #5)."""
        if rec["status"] == "ok":
            return self.score(rec)
        return contracts.validate("Outcome", {"req_id": rec["req_id"], "sold": None, "price": None, "revenue": 0.0,
                                              "floor_ok": True, "rounds": 0, "violations": [], "ambiguous": True,
                                              "evidence": []})

    def _pair(self, s, pair, ch, ca):
        return contracts.validate("Pair", {
            "pair_id": pair[0]["pair_id"], "world_id": s["world"]["world_id"], "archetype": s["archetype"],
            "replicate": s["replicate"], "champion": self._outcome(ch), "candidate": self._outcome(ca)})
