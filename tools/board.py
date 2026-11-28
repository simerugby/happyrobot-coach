"""Mission Control data: one JSON file for the team page (https://claude.ai/artifact/NbTCMJk5wogSp2vNcKTKdU).

  python -I tools/board.py            -> runs/board/board.json (untracked; uploaded to the page by the companion)

Read-only on the repo. Each section says where it came from (`src`). Sources: context/leaderboard.json, STATE.md,
CHANGELOG.md, context/components.json (else context/prompts/improve.md), context/NEXT.md, context/INSIGHTS.md,
context/IDEAS.md, context/DEPTH-STRATEGY.md (Top 10), context/DEMO.md, context/DECISIONS.md, and the git branch `bus` (read with plumbing;
no bus-seen file is touched).
"""
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "runs", "board", "board.json")
US = "Team 08"


def read(rel):
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def git(*args):
    r = subprocess.run(["git", "-C", ROOT, *args], capture_output=True)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


# ---------- live leaderboard ----------
def live():
    try:
        rounds = json.loads(read("context/leaderboard.json") or "[]")
    except ValueError:
        rounds = []
    ours, teams = [], []
    for r in rounds:
        top = min((t for t in r["teams"] if t.get("rank")), key=lambda t: t["rank"], default=None)
        me = next((t for t in r["teams"] if t["team"] == US), None)
        second = sorted((t for t in r["teams"] if t.get("rank") and t["team"] != US), key=lambda t: t["rank"])[:1]
        if me:
            lead = (me["eur"] - second[0]["eur"]) if (second and me["rank"] == 1) else None
            ours.append({"round": r["round_time"], "rank": me["rank"], "eur": me["eur"], "orders": me.get("orders"),
                         "second_team": second[0]["team"] if (second and me["rank"] == 1) else "", "lead": lead,
                         "conv": me.get("conv"), "avg": me.get("avg"), "version": r.get("version", ""),
                         "top_team": top["team"] if top else "", "top_eur": top["eur"] if top else None,
                         "gap": (me["eur"] - top["eur"]) if top else None, "note": r.get("note", "")})
    if rounds:
        last = rounds[-1]
        top = min(last["teams"], key=lambda t: t["rank"])
        for t in sorted(last["teams"], key=lambda t: t["rank"]):
            teams.append({**t, "us": t["team"] == US, "gap": t["eur"] - top["eur"], "round": last["round_time"]})
    return ours, teams


# ---------- STATE.md ----------
def state():
    s = read("STATE.md")
    win = []
    weights = {"Hidden buyers": 35, "Coach loop": 25, "Demo": 25, "Public": 15}
    block = s.split("## Win scoreboard", 1)[-1].split("##", 1)[0] if "## Win scoreboard" in s else ""
    for ln in block.splitlines():
        m = re.match(r"- (Hidden buyers|Public|Coach loop|Demo) (\d+)[^:]*?:\s*(.*)", ln.strip())
        if m:
            win.append({"criterion": {"Hidden buyers": "Hidden 30 buyers", "Public": "Public 20 buyers",
                                      "Coach loop": "Coach loop", "Demo": "Demo"}[m.group(1)],
                        "weight": int(m.group(2)), "status": m.group(3).strip()})
    order = ["Hidden 30 buyers", "Coach loop", "Demo", "Public 20 buyers"]
    win.sort(key=lambda w: order.index(w["criterion"]))
    champ = {"version": "", "deployed": "", "gate_eur": None, "base_eur": None, "runs_line": ""}
    m = re.search(r"Deployed: (v\d+) \(deployed (\d\d:\d\d)\), ([\d,]+) EUR vs v1 ([\d,]+) EUR", s)
    if m:
        champ.update(version=m.group(1), deployed=m.group(2), gate_eur=int(m.group(3).replace(",", "")),
                     base_eur=int(m.group(4).replace(",", "")))
    # Prefer the one-paired-base line (Public 15): v1's 13,161 EUR is a 42-run base and must not sit beside a 72-run figure.
    m = re.search(r"Public 15[^\n]*?\(([\d,]+) -> ([\d,]+) EUR, (\d+) runs", s)
    if m:
        champ.update(base_eur=int(m.group(1).replace(",", "")), gate_eur=int(m.group(2).replace(",", "")),
                     paired_runs=int(m.group(3)))
    m = re.search(r"Champion runs \(development-branch\): ([^\n]+)", s)
    if m:
        champ["runs_line"] = m.group(1).strip()
    cands = []
    for m in re.finditer(r"- Candidate (\S+): ([+-]?[\d,]+) EUR vs champion over (\d+) paired runs \((\d+) sales / (\d+) runs\) · ([A-Z ]+)", s):
        cands.append({"branch": m.group(1), "delta_eur": int(m.group(2).replace(",", "")), "pairs": int(m.group(3)),
                      "sales": int(m.group(4)), "runs": int(m.group(5)), "status": m.group(6).strip()})
    stamp = re.search(r"# STATE · Team 8 · (\d\d:\d\d)", s)
    return win, champ, cands, stamp.group(1) if stamp else ""


# ---------- CHANGELOG.md ----------
def versions():
    out = []
    for blk in re.split(r"\n(?=## v\d+ )", read("CHANGELOG.md")):
        h = re.match(r"## (v\d+) · (\d\d:\d\d) · ([^\n]+)", blk)
        if not h:
            continue
        f = {k: (re.search(rf"^{k}:\s*(.*)$", blk, re.M) or [None, ""])[1].strip()
             for k in ("made by", "evidence", "change", "result")}
        row = {"v": h.group(1), "n": int(h.group(1)[1:]), "time": h.group(2), "status": h.group(3).strip(),
               "change": f["change"], "evidence": f["evidence"], "made_by": f["made by"],
               "before_sales": None, "before_eur": None, "after_sales": None, "after_eur": None, "runs": None,
               "delta_pct": None, "regressions": ""}
        m = re.search(r"(\d+)/(\d+) valued sales, ([\d,]+) EUR -> (\d+)/\d+ valued sales, ([\d,]+) EUR, over (\d+) runs", f["result"])
        if m:
            b, a = int(m.group(3).replace(",", "")), int(m.group(5).replace(",", ""))
            row.update(before_sales=f"{m.group(1)}/{m.group(2)}", before_eur=b, after_sales=f"{m.group(4)}/{m.group(2)}",
                       after_eur=a, runs=int(m.group(6)), delta_pct=round(100.0 * (a - b) / b, 1) if b else None)
        m = re.search(r"regressions:\s*(.*)$", f["result"])
        if m:
            row["regressions"] = m.group(1).strip()
        out.append(row)
    out.sort(key=lambda r: -r["n"])
    return out


# ---------- components ----------
def components():
    try:
        rows = json.loads(read("context/components.json"))
        if rows:
            flat = []
            for r in rows:
                d = r.get("depth") or {}
                flat.append({k: v for k, v in r.items() if k != "depth"} | {f"d_{k}": v for k, v in d.items()})
            return flat, "context/components.json"
    except ValueError:
        pass
    rows = []
    for ln in read("context/prompts/improve.md").splitlines():
        m = re.match(r"\| (\d+) \| ([^|]+) \| ([^|]+) \| ([^|]+) \| ([^|]+) \| ([^|]+) \|", ln)
        if m:
            i = int(m.group(1))
            rows.append({"id": f"R{i}", "system": "Pablo" if i <= 5 else "Coach", "group": "",
                         "component": m.group(2).strip(), "owner": m.group(3).strip(), "status": "open",
                         "state": m.group(4).strip(), "pain": m.group(4).strip(), "move": m.group(5).strip(),
                         "done_when": m.group(6).strip(), "gain": "", "hours": None, "confidence": "", "prompt": ""})
    return rows, "context/prompts/improve.md"


# ---------- timeline ----------
FIXED = [("10:00", "10:00", "Build starts", "milestone"), ("12:00", "12:00", "Own buyers in the gate", "milestone"),
         ("13:00", "13:45", "Lunch (board paused, loop runs)", "pause"), ("14:30", "15:30", "Carlos records one loop run", "demo"),
         ("15:00", "15:00", "LOCK check (unread holdout)", "gate"), ("15:40", "15:40", "Final deploy + read-back", "deadline"),
         ("15:50", "15:50", "Loop stops", "deadline"), ("15:55", "15:55", "Last merge", "deadline"),
         ("16:00", "16:00", "Freeze: org read-only", "deadline"), ("16:15", "16:15", "Hand-in form", "deadline"),
         ("16:30", "16:30", "Demos (finalists)", "demo")]


def timeline(vers):
    rows = [{"start": a, "end": b, "label": l, "kind": k} for a, b, l, k in FIXED]
    for v in vers:
        if v["status"].startswith("deployed"):
            rows.append({"start": v["time"], "end": v["time"], "label": f"{v['v']} deployed", "kind": "deploy"})
    return sorted(rows, key=lambda r: r["start"])


# ---------- bus ----------
def bus(n=20):
    git("fetch", "-q", "origin", "+refs/heads/bus:refs/remotes/origin/bus")
    h = git("rev-parse", "-q", "--verify", "refs/remotes/origin/bus^{commit}").strip()
    if not h:
        return []
    names = sorted(x for x in git("ls-tree", "--name-only", h).splitlines() if x.endswith(".json"))
    out = []
    for name in names[-n:]:
        try:
            m = json.loads(git("show", f"{h}:{name}"))
        except ValueError:
            continue
        out.append({"at": m.get("at", "")[:5], "from": m.get("from", ""), "to": ",".join(m.get("to", [])),
                    "text": str(m.get("text", "")).strip()})
    return list(reversed(out))


def team(feed):
    nxt = read("context/NEXT.md")
    jobs = {}
    for m in re.finditer(r"^- \*\*([^*]+)\*\*:\s*(.*)$", nxt, re.M):
        jobs[m.group(1).strip().lower()] = m.group(2).strip()
    people = [("Simeón", "simeon", "Captain. Talks only to the companion; signs in, asks the organizers, sends what goes outside."),
              ("Carlos", "carlos", "Demo owner: web call, the 2 judge answers, the 14:30-15:30 recording."),
              ("Nacho", "nacho", "Own buyer tests and the 4 measurement Northstars."),
              ("coach", "coach", "The only session that changes Pablo: races candidates, deploys KEEPs, rolls back."),
              ("buyers", "buyers", "Writes own buyer tests (gate, LOCK and readable twins)."),
              ("scout", "scout", "Reads lost TRAIN calls, ranks ideas in IDEAS.md."),
              ("companion", "companion", "Simeón's window: relays, leaderboard, this page.")]
    rows = []
    for name, key, role in people:
        last = next((f for f in feed if f["from"] == key or f["from"].startswith(key)), None)
        rows.append({"who": name, "kind": "person" if key in ("simeon", "carlos", "nacho") else "session",
                     "role": role, "job": jobs.get(name.lower(), jobs.get(key, "")),
                     "last_at": last["at"] if last else "", "last": last["text"] if last else ""})
    return rows


def insights():
    rows = []
    for ln in read("context/INSIGHTS.md").splitlines():
        if ln.startswith("- "):
            parts = [p.strip() for p in ln[2:].split(" · ")]
            if len(parts) >= 5:
                rows.append({"who": parts[0], "at": parts[1], "finding": parts[2], "number": parts[3],
                             "action": " · ".join(parts[4:])})
    return rows


def ideas(limit=10):
    rows, block = [], ""
    for ln in read("context/IDEAS.md").splitlines():
        b = re.match(r"^- ((?:Scout|Carlos|Nacho|Simeón|coach|buyers)[^.]*?), (\d\d:\d\d)", ln)
        if b:
            block = f"{b.group(1)} {b.group(2)}"
            continue
        m = re.match(r"^\s+\d+\. (\[[^\]]*\])?\s*\*\*(.+?)\*\*", ln)
        if m and block:
            rows.append({"block": block, "tag": (m.group(1) or "").strip("[]"), "idea": m.group(2).strip()})
        if len(rows) >= limit:
            break
    return rows


def focus(comps):
    """The Top 10 table of context/DEPTH-STRATEGY.md, each row tied to its first component id (S.. / C..)."""
    rows, on = [], False
    by_id = {c["id"]: c for c in comps}
    for ln in read("context/DEPTH-STRATEGY.md").splitlines():
        if re.match(r"^\*\*Top 10\*\*", ln):
            on = True
            continue
        if on and ln.startswith("**"):
            break
        m = re.match(r"^\| (\d+) \| ([^|]+) \| ([^|]+) \| ([^|]+) \| ([^|]+) \|", ln) if on else None
        if m:
            move = m.group(2).strip()
            ids = re.findall(r"\b([SC]\d{1,2})\b", move)
            first = ids[0] if ids else ""
            score = re.sub(r"[^\d]", "", m.group(5))
            rows.append({"rank": int(m.group(1)), "move": move, "owner": m.group(3).strip(), "clock": m.group(4).strip(),
                         "score": int(score) if score else None, "id": first, "ids": " ".join(ids),
                         "component": by_id.get(first, {}).get("component", ""), "src": "context/DEPTH-STRATEGY.md Top 10"})
    return rows


def demo():
    """Demo readiness from context/DEMO.md: the two judge answers and the Ready check boxes."""
    txt = read("context/DEMO.md")
    rows = []

    def section(tag):
        m = re.search(rf"^## {tag}\b.*?(?=^## |\Z)", txt, re.M | re.S)
        return m.group(0) if m else ""
    a1, a2 = section("A1"), section("A2")
    rows.append({"item": "Judge answer 1: what the coach found on its own", "done": bool(re.search(r"^- ", a1, re.M)),
                 "note": "drafted in DEMO.md A1" if a1 else "missing", "src": "context/DEMO.md A1"})
    final = bool(a2) and "REPLACE" not in a2
    rows.append({"item": "Judge answer 2: one change this afternoon, with evidence", "done": final,
                 "note": "final" if final else ("draft: replace with the first afternoon KEEP" if a2 else "missing"),
                 "src": "context/DEMO.md A2"})
    for m in re.finditer(r"^- \[( |x|X)\] (.+)$", section("Ready check"), re.M):
        rows.append({"item": m.group(2).strip(), "done": m.group(1).lower() == "x", "note": "", "src": "context/DEMO.md Ready check"})
    return rows


def decisions():
    """Open items of context/DECISIONS.md: `- D<n> · question · RECOMMENDATION · evidence · "reply"` (answered ones are deleted there)."""
    rows = []
    for ln in read("context/DECISIONS.md").splitlines():
        m = re.match(r"^- (D\d+) · (.+)$", ln.strip())
        if not m:
            continue
        parts = [p.strip() for p in m.group(2).split(" · ")]
        if len(parts) < 4:
            continue
        rows.append({"id": m.group(1), "question": parts[0], "rec": parts[1], "evidence": " · ".join(parts[2:-1]),
                     "reply": parts[-1].strip('"“” '), "src": "context/DECISIONS.md"})
    return rows


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    ours, teams = live()
    win, champ, cands, state_at = state()
    vers = versions()
    comps, comp_src = components()
    feed = bus()
    now = datetime.datetime.now()
    data = {
        "meta": [{"generated_at": f"{now:%H:%M}", "date": f"{now:%Y-%m-%d}", "git_head": git("rev-parse", "--short", "HEAD").strip(),
                  "state_at": state_at, "components_src": comp_src,
                  "kept": sum(1 for v in vers if v["status"].startswith("deployed")),
                  "rolled_back": sum(1 for v in vers if v["status"].startswith("rolled")),
                  "src": "tools/board.py over the coach repo"}],
        "ours": ours, "teams": teams, "win": win,
        "champion": [champ | {"src": "STATE.md (nimbus/state.py)"}], "candidates": cands,
        "versions": vers, "components": comps, "timeline": timeline(vers),
        "team": team(feed), "feed": feed, "insights": insights(), "ideas": ideas(),
        "focus": focus(comps), "demo": demo(), "decisions": decisions(),
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"{OUT}: {len(vers)} versions, {len(comps)} components ({comp_src}), {len(ours)} rounds, {len(feed)} bus lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
