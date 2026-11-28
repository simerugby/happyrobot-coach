"""B10 part 2 timing: per round, the twin race span (first t0 to last t1 over its race and placebo conversations)
read from a run's transcripts/ folder (one RunRecord JSON per conversation, file name = quoted req_id).

    python -I bench/race_timing.py runs/b10-race [more run folders]

Prints one JSON line per run: {run, rounds: {r<n>: {conversations, minutes, stages, cards_s0, non_ok}}}.
cards_s0 = distinct candidate arms in the race's first stage (Sequential Halving 4 -> 2 -> 1 is complete when the
stages are s0, s1, s2).
"""
import datetime as _dt
import json
import os
import sys
import urllib.parse


def _ts(s):
    return _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def spans(run):
    d = os.path.join(run, "transcripts")
    by = {}
    for f in os.listdir(d):
        name = urllib.parse.unquote(f)
        if "-race-" not in name and "-placebo-" not in name:
            continue
        with open(os.path.join(d, f), encoding="utf-8") as fh:
            rec = json.load(fh)
        rnd, _, rest = name.partition("-")
        by.setdefault(rnd, []).append((_ts(rec["t0"]), _ts(rec["t1"]), name, rest.split(":")[0], rec.get("status")))
    out = {}
    for rnd, v in sorted(by.items()):
        t0, t1 = min(x[0] for x in v), max(x[1] for x in v)
        s0_arms = {x[2].split(":")[-1].split("~")[0] for x in v if x[3] == "race-s0"}
        out[rnd] = {"conversations": len(v), "minutes": round((t1 - t0).total_seconds() / 60, 2),
                    "start": t0.isoformat(), "end": t1.isoformat(), "stages": sorted({x[3] for x in v}),
                    "cards_s0": len(s0_arms), "non_ok": sum(1 for x in v if x[4] != "ok")}
    return out


if __name__ == "__main__":
    for r in sys.argv[1:]:
        print(json.dumps({"run": r, "rounds": spans(r)}, sort_keys=True))
