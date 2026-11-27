"""runs/transcripts/<req_id>.json: one RunRecord per conversation the loop runs (CONTRACT layout; B09
resolves every cited run here).

Req ids carry ':' (scheduler, composer), which Windows refuses in a file name, so the name is the req id
percent-encoded: `path(dir, req_id)` is the only way to find a transcript. Writes are atomic (temp file,
then os.replace). A failed write is counted and reported on stderr, never raised: the gate keeps running.

Recording(sim, store) wraps a Simulator so that every record it delivers (run and replay) is written first.
"""
import json
import os
import sys
import threading
import urllib.parse

SAFE = "-_.~@+=,"    # kept as is; every other character, ':' and '%' included, is %-escaped


def filename(req_id):
    return urllib.parse.quote(str(req_id), safe=SAFE) + ".json"


def path(directory, req_id):
    return os.path.join(directory, filename(req_id))


def read(directory, req_id):
    with open(path(directory, req_id), encoding="utf-8") as f:
        return json.load(f)


class Store:
    def __init__(self, directory):
        self.dir = str(directory)
        self.written, self.errors = 0, 0
        self._lock = threading.Lock()

    def write(self, rec):
        target = path(self.dir, rec["req_id"])
        tmp = f"{target}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False, sort_keys=True)
            os.replace(tmp, target)
        except OSError as e:
            with self._lock:
                self.errors += 1
            print(f"transcripts: {rec.get('req_id')} not written ({e})", file=sys.stderr, flush=True)
            return False
        with self._lock:
            self.written += 1
        return True


class Recording:
    """A Simulator whose delivered records are written to a Store; every other attribute is the wrapped one's."""

    def __init__(self, sim, store):
        self._sim, self.store = sim, store

    def __getattr__(self, name):
        if name in ("_sim", "store"):
            raise AttributeError(name)
        return getattr(self._sim, name)

    def run(self, reqs, on_done):
        def done(rec):
            self.store.write(rec)
            on_done(rec)
        return self._sim.run(reqs, done)

    def replay(self, rec, pivot_i, arm, n):
        out = self._sim.replay(rec, pivot_i, arm, n)
        for r in out:
            self.store.write(r)
        return out
