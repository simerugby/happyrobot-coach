"""Captain Brief: Simeón's one-screen overview, rendered from the repo: python -I tools/brief.py

Reads context/LEADERBOARD.md (last row), STATE.md, CHANGELOG.md, context/DECISIONS.md, context/INSIGHTS.md,
context/components.json and the git branch `bus` (plumbing only, no bus-seen file is touched).
Writes runs/brief/captain.html; republish that path with the Artifact tool to keep the same URL.
"""
import datetime
import html
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "runs", "brief", "captain.html")
MC = "https://claude.ai/artifact/NbTCMJk5wogSp2vNcKTKdU"
DEADLINES = [("13:45", "lunch ends"), ("15:00", "LOCK check"), ("15:40", "final deploy + read-back"),
             ("15:55", "last merge"), ("16:15", "hand-in form"), ("16:30", "demos")]
E = html.escape


def read(rel):
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def git(*args):
    r = subprocess.run(["git", "-C", ROOT, *args], capture_output=True)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def cut(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def board():
    rows = [ln for ln in read("context/LEADERBOARD.md").splitlines() if ln.startswith("| ") and not ln.startswith("| read")]
    if not rows:
        return None
    c = [x.strip().replace("**", "") for x in rows[-1].strip("|").split("|")]
    return {"read": c[0], "round": c[1], "rank": c[2].split(" of ")[0], "of": c[2].split(" of ")[-1], "eur": c[3],
            "orders": c[4], "conv": c[5], "first": c[6], "gap": c[7]}


def state():
    s = read("STATE.md")
    dep = re.search(r"Deployed: (\S+) \(deployed (\d\d:\d\d)\)", s)
    cands = []
    decided = set(re.findall(r"fork (coach/[\w.-]+)", read("CHANGELOG.md")))
    for m in re.finditer(r"Candidate (\S+): ([+-][\d,]+) EUR vs champion over (\d+) paired runs.*?IN FLIGHT", s):
        if not m.group(1).startswith("champ") and m.group(1) not in decided:
            race = int((re.search(r"/r(\d+)-", m.group(1)) or [0, 0])[1])
            cands.append((race, int(m.group(2).replace(",", "")), m.group(1), m.group(2), m.group(3)))
    demo = re.search(r"Demo 25: (\d+)/(\d+) ready", s)
    lock0 = "LOCK runs saved: 0" in s
    return {"ver": dep.group(1) if dep else "?", "at": dep.group(2) if dep else "?",
            "best": max(cands) if cands else None, "demo": demo.groups() if demo else None, "lock0": lock0,
            "stamp": (re.search(r"STATE · Team 8 · (\d\d:\d\d)", s) or [None, "?"])[1]}


def bus(n=60):
    git("fetch", "-q", "origin", "+refs/heads/bus:refs/remotes/origin/bus")
    ref = "refs/remotes/origin/bus"
    out = []
    for name in sorted(x for x in git("ls-tree", "--name-only", ref).splitlines() if x.endswith(".json"))[-n:]:
        try:
            out.append(json.loads(git("show", f"{ref}:{name}")))
        except ValueError:
            pass
    return out


def changelog():
    out = []
    for m in re.finditer(r"^## (v\d+) · (\d\d:\d\d) · (.+)$", read("CHANGELOG.md"), re.M):
        body = read("CHANGELOG.md")[m.end(): m.end() + 900]
        ch = re.search(r"^change:\s+(.+)$", body, re.M)
        out.append({"v": m.group(1), "at": m.group(2), "status": m.group(3).strip(), "change": ch.group(1) if ch else ""})
    return out


def decisions():
    out = []
    for ln in read("context/DECISIONS.md").splitlines():
        if not re.match(r"- D\d+ · ", ln):
            continue
        p = ln[2:].split(" · ")
        i = next((k for k in range(2, len(p) - 1) if p[k].strip().isupper() and len(p[k]) <= 12), len(p) - 3)
        out.append({"id": p[0], "q": " · ".join(p[1:i]), "rec": p[i].strip(), "ev": " · ".join(p[i + 1:-1]),
                    "reply": re.findall(r'"([^"]+)"', p[-1]) or [p[-1].strip()]})
    return out


KEYS = [("KEEP", r"KEEP[^.]*deploy|DEPLOYED|deployed v\d+"), ("BLOCKER", r"BLOCKER|blocked|DECISION NEEDED"),
        ("MERGE", r"MERGED|merged \(PR #"), ("FINDING", r"DONE|INSIGHTS|ORGANIZERS|IDEAS\.md batch|Insight")]


def events():
    ev, now = [], datetime.datetime.now().strftime("%H:%M")
    logged = {c["v"] for c in changelog()}
    for c in changelog()[:3]:
        kind = "KEEP" if c["status"] == "deployed" else "ROLLBACK"
        ev.append((c["at"], kind, f"{c['v']} {c['status']}: {cut(c['change'], 120)}", "CHANGELOG.md " + c["v"]))
    for m in bus():
        t, who = str(m.get("text", "")), m.get("from", "")
        if any(f"CHANGELOG {v})" in t or f"CHANGELOG {v}," in t or f"CHANGELOG {v}:" in t for v in logged):
            continue
        for kind, rx in KEYS:
            if re.search(rx, t):
                ev.append((str(m.get("at", ""))[:5], kind, f"{who}: {cut(t, 130)}", f"bus · {who} · {m.get('at', '')}"))
                break
    for ln in read("context/INSIGHTS.md").splitlines():
        m = re.match(r"- ([\w+-]+) · (\d\d:\d\d) · (.+)$", ln)
        if m:
            ev.append((m.group(2), "FINDING", f"{m.group(1)}: {cut(m.group(3).split(' · ')[0], 130)}", "INSIGHTS.md"))
    soon = (datetime.datetime.now() + datetime.timedelta(minutes=5)).strftime("%H:%M")
    ev = [e for e in ev if e[0] and e[0] <= soon]  # a stamp far past now is a wrong clock, not news
    ev.sort(key=lambda e: e[0], reverse=True)
    rank = {"KEEP": 0, "BLOCKER": 1, "MERGE": 2, "ROLLBACK": 3, "FINDING": 4}
    cap = {"ROLLBACK": 2, "FINDING": 3}
    seen, pool = set(), []
    for e in ev[:16]:
        if e[2][:60] not in seen:
            seen.add(e[2][:60])
            pool.append(e)
    out, used = [], {}
    for e in sorted(pool, key=lambda e: rank[e[1]]):
        if used.get(e[1], 0) < cap.get(e[1], 6) and len(out) < 6:
            out.append(e)
            used[e[1]] = used.get(e[1], 0) + 1
    return sorted(out, key=lambda e: e[0], reverse=True)


def risks(st):
    out = []
    if st["demo"] and st["demo"][0] != st["demo"][1]:
        out.append(("Demo", f"{st['demo'][0]} of {st['demo'][1]} demo parts ready: the live web call is not rehearsed and the loop recording is due 14:30-15:30.", "STATE.md · context/DEMO.md"))
    if st["lock0"]:
        out.append(("LOCK", "The ~15:00 LOCK check has not run yet (0 LOCK runs saved); it is the only unread proof for the hidden 30.", "STATE.md"))
    try:
        comps = json.loads(read("context/components.json"))
    except ValueError:
        comps = []
    for c in comps:
        if c.get("status") == "needs" and len(out) < 3:
            out.append((c.get("short", c["id"]), cut(c.get("pain", ""), 150), "COMPONENTS · " + c["id"]))
    return out[:3]


def tile(title, big, unit, sm, src, body):
    return (f'<div class="tile" tabindex="0" data-t="{E(title)}" data-b="{E(body)}" data-s="{E(src)}">'
            f'<div class="k">{E(title)}</div><div class="big">{big}<i>{E(unit)}</i></div><div class="sm">{sm}</div></div>')


def render():
    lb, st, dec, ev, rk = board(), state(), decisions(), events(), risks(state())
    now = datetime.datetime.now().strftime("%H:%M")
    coach = [m for m in bus() if m.get("from") == "coach"]
    last_coach = str(coach[-1].get("text", "")) if coach else "no coach line yet"
    t1 = tile("Live board", f'<span class="n">#{E(lb["rank"])}</span> ', f'of {lb["of"]}',
              f'<span class="n">{E(lb["eur"])} EUR</span> · {E(lb["orders"])} orders · #1 {E(lb["first"])}<br><span class="note">same v6; the board re-scores every round</span>',
              f"context/LEADERBOARD.md, read {lb['read']}", f"Round {lb['round']}. Gap to #1: {lb['gap']} EUR. Conversion {lb['conv']}. The 16:00 final scores the deployed agent several times; this number is one draw.") if lb else ""
    t2 = tile("Live agent", f'<span class="n">{E(st["ver"])}</span> ', "since " + st["at"],
              "the only change the coach has kept; every other candidate so far was rolled back by the gate",
              "STATE.md · CHANGELOG.md", "Deployed version of Pablo and the time it went live.")
    if st["best"]:
        b = st["best"]
        t3 = tile("Best candidate racing", f'<span class="n">{E(b[3])}</span> ', "EUR",
                  f'{E(b[2])} · over {E(b[4])} paired runs · not a verdict yet', "STATE.md (latest race in flight)",
                  "Running EUR difference against the champion on the same tests and repeats. Latest coach line: " + cut(last_coach, 300))
    else:
        t3 = tile("Best candidate racing", "—", "", E(cut(last_coach, 120)), "bus · coach", last_coach)
    t4 = ('<div class="tile" tabindex="0" data-t="Next deadline" data-b="Minutes to the next fixed time, counted live in your browser." '
          'data-s="context/COMPANION-HANDOFF.md timeline"><div class="k">Next deadline</div><div class="big"><span class="n" id="mins">—</span><i> min</i></div>'
          '<div class="sm" id="dl">—</div></div>')
    cards = "".join(
        f'<article class="dec"><div class="dh"><span class="did n">{E(d["id"])}</span><span class="chip {"go" if d["rec"] in ("YES", "DO IT") else "stop" if d["rec"].startswith("NO") else "ask"}">'
        f'{"✓ " if d["rec"] in ("YES", "DO IT") else "✕ " if d["rec"].startswith("NO") else "? "}{E(d["rec"])}</span></div>'
        f'<h3>{E(d["q"])}</h3><p class="ev" tabindex="0" data-t="Evidence · {E(d["id"])}" data-b="{E(d["ev"])}" data-s="context/DECISIONS.md">{E(cut(d["ev"], 230))}</p>'
        f'<div class="rep"><span class="lab">reply</span>'
        + "".join(f'<button class="cp" data-c="{E(r)}"><code>{E(r)}</code><span>copy</span></button>' for r in d["reply"])
        + "</div></article>" for d in dec) or '<p class="none">Nothing needs you right now.</p>'
    evs = "".join(f'<li tabindex="0" data-t="{E(k)} · {E(t)}" data-b="{E(x)}" data-s="{E(s)}"><span class="n tm">{E(t)}</span>'
                  f'<span class="badge {k.lower()}">{E(k)}</span><span class="tx">{E(cut(x, 140))}</span></li>' for t, k, x, s in ev)
    rks = "".join(f'<li tabindex="0" data-t="{E(a)}" data-b="{E(b)}" data-s="{E(s)}"><span class="rt">{E(a)}</span><span>{E(b)}</span></li>' for a, b, s in rk) \
        or "<li><span>No open risk.</span></li>"
    dl = json.dumps(DEADLINES)
    return TEMPLATE.format(now=now, stamp=E(st["stamp"]), t1=t1, t2=t2, t3=t3, t4=t4, ndec=len(dec), cards=cards,
                           evs=evs, rks=rks, mc=MC, dl=dl)


TEMPLATE = """<title>Captain Brief</title>
<meta name="claude:viewport-fit-sides" content="cover">
<meta name="description" content="Team 8, HappyRobot x Claude hackathon: where we stand, what needs the captain, what changed. Rebuilt from the coach repo.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter+Tight:wght@400;500;700;800&family=JetBrains+Mono:wght@400;600&display=swap">
<style>
/* House style 2026-11-28 (directed). Single dark theme by choice; every colour is set here. */
:root{{color-scheme:dark;
  --serif:"Instrument Serif",Georgia,"Times New Roman",serif;--sans:"Inter Tight","Helvetica Neue",Arial,system-ui,sans-serif;
  --mono:"JetBrains Mono",ui-monospace,Consolas,monospace;
  --pass:#2FB37A;--fail:#E5484D;--pend:#8A97AB;--ink:#141414;--cream:#F3EEE3;--red:#D8352A;
  --pink:#FF2E88;--teal:#5CC8D6;--amber:#F2B45A;--gold:#F5B83D}}
*{{box-sizing:border-box}}
body{{margin:0;background:#0A0A0B;color:#EDEDED;font:15px/1.45 var(--sans);-webkit-font-smoothing:antialiased}}
a{{color:inherit}}
.wrap{{max-width:980px;margin:0 auto;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}}
section{{padding-block:34px 30px;position:relative}}
h1,h2,h3{{margin:0;text-wrap:balance}}
.n{{font-family:var(--mono);font-variant-numeric:tabular-nums;white-space:nowrap}}
.kicker{{font:600 11px/1.3 var(--mono);letter-spacing:.14em;text-transform:uppercase}}
.q{{font:italic 400 clamp(19px,2.2vw,24px)/1.2 var(--serif);margin:10px 0 4px}}
[data-t]{{cursor:help}}
[data-t]:focus-visible,button:focus-visible,a:focus-visible{{outline:3px solid var(--pink);outline-offset:2px}}
/* hero black + pink */
.s-hero{{background:#000;padding-top:26px}}
.top{{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}
.top a{{font:600 11px/1 var(--mono);letter-spacing:.08em;text-decoration:none;border:1px solid var(--pink);color:var(--pink);padding:7px 10px;border-radius:99px}}
.side{{font:italic 400 clamp(46px,9vw,92px)/.85 var(--serif);color:var(--pink);margin-top:16px}}
.s-hero h1{{font:800 clamp(28px,4.6vw,46px)/1.02 var(--sans);letter-spacing:-.03em;margin-top:10px}}
.s-hero h1 em{{font:italic 400 1.05em var(--serif);color:var(--pink)}}
.tiles{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:20px}}
@media (max-width:820px){{.tiles{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
.tile{{border:1px solid #2a2a2e;border-radius:12px;padding:12px;background:#0B0B0D;min-width:0}}
.tile .k{{font:600 10px/1 var(--mono);letter-spacing:.12em;text-transform:uppercase;color:#9A9AA6}}
.tile .big{{font:800 clamp(26px,4vw,34px)/1 var(--sans);letter-spacing:-.02em;margin-top:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.tile .big i{{font:italic 400 .62em var(--serif);color:var(--pink);letter-spacing:0}}
.tile .sm{{font-size:12.5px;color:#B9B9C2;margin-top:6px;overflow-wrap:anywhere}}
.tile .note{{color:#8A8A96;font-size:11.5px}}
/* decisions cream + red */
.s-cream{{background:var(--cream);color:var(--ink);background-image:linear-gradient(rgba(0,0,0,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(0,0,0,.045) 1px,transparent 1px);background-size:28px 28px}}
.s-cream .kicker{{color:var(--red)}}
.dhead{{display:flex;align-items:flex-end;gap:14px}}
.dhead .num{{font:400 clamp(64px,9vw,88px)/.8 var(--serif);color:var(--red)}}
.dhead h2{{font:800 clamp(24px,3.6vw,34px)/1.05 var(--sans);letter-spacing:-.02em}}
.dhead h2 em{{font:italic 400 1.06em var(--serif);color:var(--red)}}
.decs{{display:grid;gap:12px;margin-top:18px}}
.dec{{background:#FBF8F1;border:1px solid #DDD5C5;border-left:4px solid var(--red);border-radius:10px;padding:14px 16px;min-width:0}}
.dh{{display:flex;gap:10px;align-items:center}}
.did{{font-weight:600;color:#8A7F6E;font-size:12px}}
.chip{{font:600 11px/1 var(--mono);letter-spacing:.06em;padding:5px 8px;border-radius:4px;white-space:nowrap}}
.chip.go{{background:rgba(47,179,122,.16);color:#1E7A52}}.chip.stop{{background:rgba(229,72,77,.14);color:#B3272C}}.chip.ask{{border:1px dashed #8A7F6E;color:#5E5547}}
.dec h3{{font:700 17px/1.3 var(--sans);margin-top:8px}}
.dec .ev{{font-size:13.5px;color:#4A443B;margin:6px 0 0}}
.rep{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px}}
.rep .lab{{font:600 10px/1 var(--mono);letter-spacing:.12em;text-transform:uppercase;color:#8A7F6E}}
.cp{{display:inline-flex;gap:8px;align-items:center;border:1px solid #1B1B1B;background:#141414;color:#F3EEE3;border-radius:8px;padding:7px 10px;cursor:pointer;font:inherit}}
.cp code{{font:600 13px var(--mono)}}.cp span{{font:500 10px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--amber)}}
.cp.ok span{{color:var(--pass)}}
.none{{font-size:15px}}
/* since: navy HUD + teal */
.s-hud{{background:radial-gradient(900px 400px at 75% -10%,#0E2A3A 0,transparent 60%),#04101B;color:#E8EDF2}}
.s-hud .kicker{{color:var(--teal)}}
.h2{{font:800 clamp(22px,3.4vw,32px)/1.05 var(--sans);letter-spacing:-.02em}}.h2 em{{font:italic 400 1.06em var(--serif)}}
.s-hud .h2 em{{color:var(--teal)}}
ul.ev{{list-style:none;padding:0;margin:14px 0 0}}
ul.ev li{{display:grid;grid-template-columns:44px 92px minmax(0,1fr);gap:10px;align-items:start;padding:9px 0;border-bottom:1px solid rgba(92,200,214,.14);font-size:14px}}
@media (max-width:560px){{ul.ev li{{grid-template-columns:40px minmax(0,1fr)}}ul.ev .badge{{grid-column:2}}ul.ev .tx{{grid-column:1/-1}}}}
.tm{{color:#9FB3C4;font-size:12.5px}}
.badge{{font:600 10.5px/1 var(--mono);letter-spacing:.06em;padding:5px 7px;border-radius:4px;text-align:center;white-space:nowrap;justify-self:start}}
.badge.keep{{background:rgba(47,179,122,.2);color:var(--pass)}}.badge.rollback{{background:rgba(229,72,77,.18);color:#FF7A7E}}
.badge.merge{{background:rgba(92,200,214,.16);color:var(--teal)}}.badge.finding{{border:1px solid var(--amber);color:var(--amber)}}
.badge.blocker{{background:rgba(242,180,90,.2);color:var(--amber)}}
.tx{{overflow-wrap:anywhere}}
/* risks: warm + gold */
.s-warm{{background:radial-gradient(700px 300px at 15% 10%,rgba(245,184,61,.12),transparent 60%),#100D09;color:#F4EDE2}}
.s-warm .kicker{{color:var(--gold)}}.s-warm .h2 em{{color:var(--gold)}}
ul.rk{{list-style:none;padding:0;margin:14px 0 0}}
ul.rk li{{display:grid;grid-template-columns:120px minmax(0,1fr);gap:12px;padding:10px 0;border-bottom:1px solid rgba(255,255,255,.08);font-size:14px}}
@media (max-width:560px){{ul.rk li{{grid-template-columns:1fr;gap:2px}}}}
.rt{{font:600 12px var(--mono);color:var(--gold);text-transform:uppercase;letter-spacing:.06em}}
footer{{background:#000;color:#9AA;padding-block:22px 34px;font-size:12.5px}}
footer a.mc{{display:inline-block;margin-bottom:12px;font:700 15px var(--sans);color:#fff;text-decoration:none;border-bottom:2px solid var(--pink)}}
footer .src{{font:11.5px/1.6 var(--mono);color:#8A8A96}}
#card{{position:fixed;z-index:50;max-width:320px;background:#111318;color:#EDEDED;border:1px solid #2C3340;border-radius:10px;padding:11px 13px;box-shadow:0 18px 40px rgba(0,0,0,.45);font-size:13.5px;line-height:1.45;pointer-events:none;opacity:0;transform:translateY(4px);transition:opacity .12s,transform .12s}}
#card.on{{opacity:1;transform:none}}#card b{{display:block;font-size:14.5px;margin-bottom:4px}}
#card .src{{margin-top:8px;padding-top:8px;border-top:1px solid #2C3340;font:11.5px/1.4 var(--mono);color:#9AA6B6;overflow-wrap:anywhere}}
@media (prefers-reduced-motion:reduce){{*{{transition:none!important}}}}
</style>

<section class="s-hero"><div class="wrap">
  <div class="top"><div class="kicker" style="color:var(--pink)">Team 8 · Captain brief · rebuilt {now} · state {stamp}</div><a href="{mc}" target="_blank" rel="noopener">Mission Control →</a></div>
  <div class="side">captain.</div>
  <h1>Where we stand, and <em>what needs you</em>.</h1>
  <div class="tiles">{t1}{t2}{t3}{t4}</div>
</div></section>

<section class="s-cream" id="decide"><div class="wrap">
  <div class="kicker">01 · decisions for you</div>
  <p class="q">What do you need to answer now?</p>
  <div class="dhead"><div class="num">{ndec}</div><h2>decisions wait on <em>you</em>.</h2></div>
  <div class="decs">{cards}</div>
</div></section>

<section class="s-hud" id="since"><div class="wrap">
  <div class="kicker">02 · since your last look</div>
  <p class="q">What changed, newest first?</p>
  <h2 class="h2">The six moves that <em>matter</em>.</h2>
  <ul class="ev">{evs}</ul>
</div></section>

<section class="s-warm" id="risks"><div class="wrap">
  <div class="kicker">03 · risks</div>
  <p class="q">What could still cost us points?</p>
  <h2 class="h2">At most three, <em>named</em>.</h2>
  <ul class="rk">{rks}</ul>
</div></section>

<footer><div class="wrap">
  <a class="mc" href="{mc}" target="_blank" rel="noopener">Every component, race and number: Mission Control →</a>
  <div class="src">Sources: context/LEADERBOARD.md · STATE.md · CHANGELOG.md · context/DECISIONS.md · context/INSIGHTS.md · context/components.json · git branch bus. Rebuilt by tools/brief.py. Private: for the captain.</div>
</div></footer>
<div id="card" role="tooltip"></div>

<script>
(()=>{{
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s).replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));
const card=$('#card');
function show(e){{const n=e.target.closest&&e.target.closest('[data-t]');if(!n)return;
  let h=`<b>${{esc(n.dataset.t)}}</b>`;if(n.dataset.b)h+=`<div>${{esc(n.dataset.b)}}</div>`;
  if(n.dataset.s)h+=`<div class="src">source: ${{esc(n.dataset.s)}}</div>`;card.innerHTML=h;card.classList.add('on');place(e,n);}}
function place(e,n){{const r=n.getBoundingClientRect();let x=(e.clientX||r.left+r.width/2)+14,y=(e.clientY||r.bottom)+14;
  const w=card.offsetWidth,hh=card.offsetHeight;if(x+w>innerWidth-8)x=Math.max(8,innerWidth-w-8);if(y+hh>innerHeight-8)y=Math.max(8,(e.clientY||r.top)-hh-12);
  card.style.left=x+'px';card.style.top=y+'px';}}
document.addEventListener('mouseover',show);document.addEventListener('focusin',show);
document.addEventListener('mousemove',e=>{{const n=e.target.closest&&e.target.closest('[data-t]');if(card.classList.contains('on')&&n)place(e,n);}});
document.addEventListener('mouseout',e=>{{if(e.target.closest&&e.target.closest('[data-t]'))card.classList.remove('on');}});
document.addEventListener('focusout',()=>card.classList.remove('on'));
document.addEventListener('keydown',e=>{{if(e.key==='Escape')card.classList.remove('on');}});
$$('.cp').forEach(b=>b.addEventListener('click',()=>{{const t=b.dataset.c;
  const done=()=>{{b.classList.add('ok');b.querySelector('span').textContent='copied';setTimeout(()=>{{b.classList.remove('ok');b.querySelector('span').textContent='copy';}},1600);}};
  const sel=()=>{{const r=document.createRange();r.selectNodeContents(b.querySelector('code'));const s=getSelection();s.removeAllRanges();s.addRange(r);b.querySelector('span').textContent='selected';}};
  try{{navigator.clipboard.writeText(t).then(done,sel);}}catch(_){{sel();}}}}));
const DL={dl};
function tick(){{const d=new Date(),m=d.getHours()*60+d.getMinutes();
  const nx=DL.map(([t,l])=>{{const[h,mm]=t.split(':').map(Number);return[h*60+mm-m,t,l];}}).find(x=>x[0]>=0);
  $('#mins').textContent=nx?nx[0]:'0';$('#dl').textContent=nx?`${{nx[1]}} · ${{nx[2]}}`:'day done';}}
tick();setInterval(tick,30000);
}})();
</script>
"""


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(render())
    print(OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
