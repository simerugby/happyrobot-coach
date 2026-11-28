"""Append entries to CHANGELOG.md in the starter template's exact format, newest first.

Format (sources/starter/CHANGELOG.md):
  # CHANGELOG · Team <name>
  ## vN · HH:MM · deployed | rolled back
  made by:  coach | hand
  evidence: ...
  change:   ...
  result:   public set <before> -> <after>, over N runs · regressions, if any
  ...
  ## v1 · 10:00 · starting agent
  result:   public set baseline, over N runs
"public set" carries its scope (default "14 of 20: TRAIN+SELECT": LOCK is not run per change) and, once own
buyers are in the gate, a second figure "own buyers <before> -> <after>".
"""
import os
import re

INTRO = ("One entry per change your coach deployed or rolled back, newest first. "
         "Judges read this for the coach-loop mark (25%).")
STATUSES = ("deployed", "rolled back")
SCOPE = "14 of 20: TRAIN+SELECT"
_HEAD = re.compile(r"^## v(\d+) · ", re.M)


def header(team):
    return f"# CHANGELOG · Team {team}\n\n{INTRO}\n"


def _own(own):
    return f" · own buyers {own}" if own else ""


def baseline_entry(hhmm, baseline, runs, scope=SCOPE, own=None):
    return (f"## v1 · {hhmm} · starting agent\n"
            f"result:   public set ({scope}) baseline {baseline}, over {runs} runs{_own(own)}\n")


def entry(v, hhmm, status, made_by, evidence, change, before, after, runs, regressions, scope=SCOPE, own=None,
          decided=None, cost=None):
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}, got {status!r}")
    if made_by not in ("coach", "hand"):
        raise ValueError(f"made_by must be coach or hand, got {made_by!r}")
    if not re.fullmatch(r"\d\d:\d\d", hhmm):
        raise ValueError(f"time must be HH:MM, got {hhmm!r}")
    for name, val in (("evidence", evidence), ("change", change)):
        if not val or "\n" in val:
            raise ValueError(f"{name} must be one non-empty line")
    return (f"## v{v} · {hhmm} · {status}\n"
            f"made by:  {made_by}\n"
            f"evidence: {evidence}\n"
            f"change:   {change}\n"
            f"result:   public set ({scope}) {before} -> {after}, over {runs} runs{_own(own)}"
            f" · regressions: {regressions or 'none'}\n"
            + (f"decided:  {decided}\n" if decided else "")
            + (f"cost:     {cost}\n" if cost else ""))


def next_version(text):
    vs = [int(x) for x in _HEAD.findall(text)]
    return max(vs) + 1 if vs else 2


def add(path, team, hhmm, status, made_by, evidence, change, before, after, runs, regressions, scope=SCOPE, own=None,
        decided=None, cost=None):
    """Insert the next vN entry above the newest one; create the file with header + v1 if missing. Returns N."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    else:
        raise FileNotFoundError(f"{path}: write v1 first with `init`")
    v = next_version(text)
    e = entry(v, hhmm, status, made_by, evidence, change, before, after, runs, regressions, scope, own, decided, cost)
    m = _HEAD.search(text)
    text = text[:m.start()] + e + "\n" + text[m.start():] if m else text.rstrip("\n") + "\n\n" + e
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return v


def init(path, team, hhmm, baseline, runs, scope=SCOPE, own=None):
    if os.path.exists(path):
        raise FileExistsError(f"{path} exists; refuse to overwrite")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(header(team) + "\n" + baseline_entry(hhmm, baseline, runs, scope, own))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--file", default="CHANGELOG.md")
    i.add_argument("--team", required=True)
    i.add_argument("--time", default="10:00")
    i.add_argument("--baseline", required=True, help='e.g. "3/60 sales, 1,428 EUR"')
    i.add_argument("--runs", type=int, required=True)
    a_ = sub.add_parser("add")
    a_.add_argument("--file", default="CHANGELOG.md")
    a_.add_argument("--team", default="")
    a_.add_argument("--time", required=True)
    a_.add_argument("--status", required=True, choices=STATUSES)
    a_.add_argument("--made-by", default="coach", choices=("coach", "hand"))
    a_.add_argument("--evidence", required=True)
    a_.add_argument("--change", required=True)
    a_.add_argument("--before", required=True)
    a_.add_argument("--after", required=True)
    a_.add_argument("--runs", type=int, required=True)
    a_.add_argument("--regressions", default="none")
    a_.add_argument("--decided", help='the rule that decided it, e.g. "decide.py ROLLBACK harm, L=59"')
    a_.add_argument("--cost", help='what the decision used, e.g. "266 runs, 24 min"')
    for p_ in (i, a_):
        p_.add_argument("--scope", default=SCOPE, help="which public tests the figures cover")
        p_.add_argument("--own", help='own buyers figure, e.g. "2/30 -> 6/30" (once own buyers are in the gate)')
    a = ap.parse_args(argv)
    if a.cmd == "init":
        init(a.file, a.team, a.time, a.baseline, a.runs, a.scope, a.own)
        print(f"changelog: v1 written to {a.file}")
    else:
        v = add(a.file, a.team, a.time, a.status, a.made_by, a.evidence, a.change, a.before, a.after, a.runs,
                a.regressions, a.scope, a.own, a.decided, a.cost)
        print(f"changelog: v{v} {a.status} written to {a.file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
