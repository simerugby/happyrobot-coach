"""The loop's write-ahead journal: one JSONL line per completed step, keyed by a deterministic step id.

Resume replays it: a step whose key is present is never redone, so a stopped run restarts with 0
duplicate mutating requests. Stops are cooperative (SIGINT/SIGTERM/SIGBREAK set a flag that the loop
checks between steps), so no step is ever half done when the process exits. The ledger (L8) records
decisions; this journal records progress, including the adapter results the ledger has no field for.
"""
import json
import os
import threading


class Journal:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self.data = {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        rec = json.loads(line)
                        self.data[rec["k"]] = rec["v"]

    def __contains__(self, key):
        return key in self.data

    def get(self, key, default=None):
        return self.data.get(key, default)

    def put(self, key, value):
        with self._lock:
            if key in self.data:
                raise KeyError(f"journal step {key!r} already done")
            if self.path:
                os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"k": key, "v": value}, ensure_ascii=False, sort_keys=True) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
            self.data[key] = value
        return value

    def once(self, key, fn):
        """fn()'s result, run at most once across restarts."""
        if key in self.data:
            return self.data[key]
        return self.put(key, fn())

    def keys(self, prefix):
        return [k for k in self.data if k.startswith(prefix)]
