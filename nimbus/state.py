"""Write STATE.md, the team's live scoreboard, from files only (no model, no network): python -I nimbus/state.py

Reads CHANGELOG.md (versions, deployed / rolled back, before -> after), runs/nimbus/<branch>/*.json scored with
nimbus/score.py (LOCK ids and lock/ folders are counted, never scored), nimbus/prereg.json (splits, own buyers),
nimbus/FINDINGS.md, context/NEXT.md (owner actions, demo checklist), git log and the clock.
Options: --root DIR (repo root), --now HH:MM (clock override, for tests), --out PATH (default <root>/STATE.md).
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from nimbus import score  # noqa: E402

CHAMPION = "development-branch"
V1_DIR = "coach/v1-baseline"
OWNERS = ("Simeón", "Carlos", "Nacho", "coach")
DEADLINES = (("12:00", "own buyers in the gate"), ("13:00", "lunch (leaderboard paused)"),
             ("15:40", "final merge + deploy + read-back"), ("15:50", "loop stop + screen recording done"),
             ("16:00", "freeze (org read-only)"), ("16:15", "hand-in form"), ("16:30", "demos"))
_EUR = re.compile(r"(-?\d[\d,.]*)\s*EUR")
_SALES = re.compile(r"(\d+)\s*/\s*(\d+)")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _eur(s):
    m = _EUR.search(s or "")
    return float(m.group(1).replace(",", "")) if m else None


def changelog(text):
    """[{v, hhmm, status, made_by, evidence, change, result, before_eur, after_eur}] newest first."""
    out = []
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        m = re.match(r"v(\d+) · (\d\d:\d\d) · (.+)", head.strip())
        if not m:
            continue
        e = {"v": int(m.group(1)), "hhmm": m.group(2), "status": m.group(3).strip()}
        for line in body.splitlines():
            k, sep, val = line.partition(":")
            if sep and k.strip() in ("made by", "evidence", "change", "result"):
                e[k.strip().replace(" ", "_")] = val.strip()
        res = e.get("result", "")
        if "->" in res:
            before, _, after = res.partition("->")
            e["before_eur"], e["after_eur"] = _eur(before), _eur(after)
        else:
            e["before_eur"] = e["after_eur"] = _eur(res)
            s = _SALES.search(res)
            e["sales"] = f"{s.group(1)}/{s.group(2)}" if s else None
        out.append(e)
    return out


def branch_dirs(runs_root):
    """{branch name: dir} for every folder under runs_root holding <test>-<n>.json, lock/ folders excluded."""
    out = {}
    for d, subs, files in os.walk(runs_root):
        subs[:] = [s for s in subs if s != "lock"]
        if d != runs_root and any(re.fullmatch(r".+-\d+\.json", f) for f in files):
            out[os.path.relpath(d, runs_root).replace(os.sep, "/")] = d
    return out


def score_branch(d, F, P, skip):
    """{(test, i): eur} for scored runs, plus counts of skipped (LOCK) runs and sales."""
    scored, lock_n, sales = {}, 0, 0
    for t, rs in score.score_dir(d, F, P).items():
        for i, r in enumerate(rs):
            if t in skip:
                lock_n += 1
                continue
            scored[(t, i)] = r["value_eur"]
            sales += bool(r["sold"]) and r["value_eur"] > 0
    return scored, lock_n, sales


def paired(a, b, only=None):
    keys = [k for k in a if k in b and (only is None or k[0] in only)]
    return sum(b[k] - a[k] for k in keys), len(keys)


def _decided(branch, log):
    """'v<N> <status>' of the newest CHANGELOG entry whose evidence names the branch, else None (in flight)."""
    e = next((e for e in log if re.search(r"(^|[\s,(])" + re.escape(branch) + r"([\s,)]|$)", e.get("evidence", ""))), None)
    return f"v{e['v']} {e['status']}" if e else None


def next_md(text):
    """({owner: [action, ...]}, [(done, item)]) from context/NEXT.md: '## <owner>' and '## Demo' sections."""
    acts, demo, cur = {}, [], None
    for line in text.splitlines():
        if line.startswith("## "):
            cur = line[3:].strip()
            continue
        m = re.match(r"\s*[-*]\s+(\[( |x|X)\]\s+)?(.+)", line)
        if not m or cur is None:
            continue
        if cur.lower() == "demo":
            demo.append((m.group(2) in ("x", "X"), m.group(3).strip()))
        else:
            acts.setdefault(cur, []).append(m.group(3).strip())
    return acts, demo


def _min(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _fmt(x):
    return f"{x:+,.0f}" if x is not None else "?"


def git_log(root, n=3):
    try:
        out = subprocess.run(["git", "-C", root, "log", f"-{n}", "--format=%h %ad %s", "--date=format:%H:%M"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line[:110] for line in out.splitlines() if line.strip()]


def build(root, now):
    F = score.load_fields(os.path.join(root, "nimbus", "fields.json"))
    P = score.load_policy(os.path.join(root, "nimbus", "policy.json"))
    pre = json.loads(_read(os.path.join(root, "nimbus", "prereg.json")) or "{}")
    splits, own = pre.get("splits", {}), pre.get("own", {})
    lock_ids = set(splits.get("LOCK", [])) | set(own.get("LOCK", []))
    own_sel = set(own.get("SELECT", []))
    log = changelog(_read(os.path.join(root, "CHANGELOG.md")))
    base = next((e for e in log if e["status"] == "starting agent"), None)
    deployed = next((e for e in log if e["status"] == "deployed"), base)
    rolled = [e for e in log if e["status"] == "rolled back"]
    coach_made = [e for e in log if e.get("made_by") == "coach" and e["status"] != "starting agent"]
    branches = {}
    for name, d in sorted(branch_dirs(os.path.join(root, "runs", "nimbus")).items()):
        branches[name] = score_branch(d, F, P, lock_ids)
    champ = branches.get(CHAMPION, ({}, 0, 0))[0]
    acts, demo = next_md(_read(os.path.join(root, "context", "NEXT.md")))
    findings = re.findall(r"^\d+\.\s+\*\*(.+?)\*\*", _read(os.path.join(root, "nimbus", "FINDINGS.md")), re.M)

    L = [f"# STATE · Team 8 · {now} (generated by `python -I nimbus/state.py`; edit context/NEXT.md, not this)", ""]
    L.append("## Win scoreboard")
    if own_sel and V1_DIR in branches and CHAMPION in branches:
        d, n = paired(branches[V1_DIR][0], champ, own_sel)
        own_s = f"own buyers {_fmt(d)} EUR deployed vs v1 over {n} paired runs"
    elif own_sel:
        own_s = f"{len(own_sel)} own SELECT buyers in prereg, no v1 runs on them yet"
    else:
        own_s = "NO own buyers in the gate yet (Nacho, 12:00)"
    lock_n = sum(b[1] for b in branches.values())
    L.append(f"- Hidden buyers 35 (EUR gain on 30 unseen; proxy own buyers + LOCK): {own_s} · LOCK runs saved: "
             f"{lock_n} (read once ~15:00)")
    # one base: the deployed entry's own paired before -> after (same tests and repeats), with its n
    dep = deployed if deployed is not base else None
    gain = (dep["after_eur"] - dep["before_eur"]) if dep and dep.get("after_eur") is not None \
        and dep.get("before_eur") is not None else None
    m_n = re.search(r"over (\d+) runs", (dep or {}).get("result", ""))
    L.append(f"- Public 15 (EUR gain on the 20): {_fmt(gain)} EUR, deployed v{dep['v'] if dep else '?'} vs its champion on "
             f"one paired base ({(dep or {}).get('before_eur') or 0:,.0f} -> {(dep or {}).get('after_eur') or 0:,.0f} EUR"
             f"{', ' + m_n.group(1) + ' runs' if m_n else ''}; CHANGELOG, public TRAIN+SELECT)")
    L.append(f"- Coach loop 25: {len(coach_made)} coach-made entries with run evidence, "
             f"{sum(1 for e in rolled if e.get('made_by') == 'coach')} automatic rollbacks "
             f"({'OK' if rolled else 'NONE YET: need one'})")
    dd = sum(1 for done, _ in demo if done)
    L.append(f"- Demo 25: {dd}/{len(demo) or 3} ready" + (" · missing: " + "; ".join(re.split(r"[:(]", i)[0].strip() for done, i in demo if not done)
                                                         if demo and dd < len(demo) else ""))
    L += ["", "## Now"]
    if deployed:
        L.append(f"- Deployed: v{deployed['v']} ({deployed['status']} {deployed['hhmm']}), "
                 f"{deployed['after_eur'] or 0:,.0f} EUR vs v1 {base['after_eur'] if base else 0:,.0f} EUR "
                 f"({base.get('sales') or '?'} valued sales, CHANGELOG v1)" + (
                     f" · rolled back: {', '.join('v' + str(e['v']) for e in rolled)}" if rolled else ""))
    if CHAMPION in branches:
        s, _, sales = branches[CHAMPION]
        L.append(f"- Champion runs ({CHAMPION}): {sum(s.values()):,.0f} EUR, {sales} valued sales, {len(s)} runs, "
                 f"{sum(s.values()) / max(len(s), 1):.0f} EUR/run")
    cands = []
    for name, (s, _, sales) in branches.items():
        if name in (CHAMPION, V1_DIR):
            continue
        d, n = paired(champ, s)
        cands.append((d, name, n, sales, len(s)))
    for d, name, n, sales, total in sorted(cands, key=lambda c: (_decided(c[1], log) is None, c[0]), reverse=True)[:3]:
        done = _decided(name, log)
        L.append(f"- Candidate {name}: {_fmt(d)} EUR vs champion over {n} paired runs ({sales} sales / {total} runs)"
                 + (f" · {done}" if done else " · IN FLIGHT"))
    if not cands:
        L.append("- No candidate in flight")
    L += ["", "## Next actions (context/NEXT.md)"]
    for o in OWNERS + tuple(k for k in acts if k not in OWNERS and k.lower() != "demo"):
        if o in acts:
            L.append(f"- **{o}**: " + " · ".join(acts[o][:3]))
    L += ["", "## Deadlines"]
    t = _min(now)
    for hhmm, what in DEADLINES:
        left = _min(hhmm) - t
        L.append(f"- {hhmm} {what}: " + (f"**{left} min left**" if left >= 0 else "passed"))
    L += ["", f"## Coach findings on its own ({len(findings)}, nimbus/FINDINGS.md)"]
    if findings:
        L.append("- " + " · ".join(f.rstrip(".") for f in findings[:3]))
    L += ["", "## Last commits"] + [f"- {c}" for c in git_log(root)]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--now", help="HH:MM (default: the local clock)")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    now = a.now or datetime.datetime.now().strftime("%H:%M")
    text = build(a.root, now)
    with open(a.out or os.path.join(a.root, "STATE.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
