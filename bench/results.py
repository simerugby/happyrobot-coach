"""bench/results.tsv: one tab-separated line per run, header written once (BENCHMARK-SPEC Rules)."""
import datetime as _dt
import os
import subprocess

FIELDS = ("id", "ts", "git_sha", "measured", "threshold", "status")
STATUSES = ("PASS", "FAIL", "NOT RUN")


def _clean(v):
    return str(v).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def git_sha(root):
    try:
        p = subprocess.run(["git", "-C", root, "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                           timeout=20)
        return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else "nogit"
    except (OSError, subprocess.SubprocessError):
        return "nogit"


def now_iso():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def append(path, bid, sha, measured, threshold, status):
    if status not in STATUSES:
        raise ValueError(f"status {status!r} not in {STATUSES}")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    row = [bid, now_iso(), sha, measured, threshold, status]
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        if new:
            f.write("\t".join(FIELDS) + "\n")
        f.write("\t".join(_clean(c) for c in row) + "\n")
    return row
