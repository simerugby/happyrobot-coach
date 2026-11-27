"""Dashboard check: static rules on index.html and the sample data, then a headless render when a
Chromium browser (Edge or Chrome) is installed. Exit 0 = pass.

    python -I dashboard/check_page.py            # from build/coach/
    python -I dashboard/check_page.py --static   # skip the browser

Static: every panel id; no network reads; no text below 16 px at the 18 px root; colours only from
the :root tokens; no banned body fonts or all-caps labels; the sample feed keeps CONTRACT.md's feed
shape; the proof skeleton holds no number; the sample renders only under ?sample=1. D14 "honest
instrument": the atlas tokens (navy and amber dark, paper light), type tokens at 16 px or more, no shadow
or gradient. Headless: the page renders the sample at 1920x1080 and 390x844 and the live feed
(runs/feed.js) with no script error, no sideways scroll, the change log, a distinct rolled-back state and
both proof panels; a missing feed renders the empty state and never a sample number; ?at=cand-<id>&zoom=1
enlarges that card. B09/D13 on the sample: light theme by default, every key number carries its n line,
times in Madrid time (never a UTC stamp), every rollback with its own decided_by, cited quotes with their
speaker role and resolved count, the LOCK line and the pinned regression-case count.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE = HERE / "index.html"
ROOT_PX = 18
FEED_KEYS = {"meta", "aa_band", "staircase", "candidates", "archetype_grid", "funnel", "production", "live", "lock"}
IDS = ("staircase", "lock", "band", "live", "funnel", "grid", "changes", "filters", "d6", "d7", "events",
       "production", "chain", "meta", "banner", "rollbacks", "cites", "regressions")
ATLAS = {"dark": ("#050A14", "#0B1322", "#24324A", "#E8EDF2", "#F2B45A", "#5CC8D6", "#E5604D"),
         "light": ("#FAFCF7", "#D3D0CC", "#1A1A1A")}
fails = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def js_object(path, var):
    text = path.read_text(encoding="utf-8")
    start = text.index("{", text.index(var))
    return json.loads(text[start:text.rindex("}") + 1])


def static():
    html = PAGE.read_text(encoding="utf-8")
    for i in IDS:
        check(f'id="{i}"' in html, f"panel id {i}")
    urls = set(re.findall(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\"'`)<>]*", html)) - {"http://www.w3.org/2000/svg"}
    check(not urls, f"no remote URLs {sorted(urls) or ''}")
    for banned in ("fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "import(", "@import", "<link"):
        check(banned not in html, f"no {banned}")
    check("../runs/feed.js" in html and "sample-feed.js" in html, "reads ../runs/feed.js, sample-feed.js for rehearsal")
    check(html.count("render(window.COACH_SAMPLE") == 1 and 'params.get("sample") === "1" && window.COACH_SAMPLE) render(window.COACH_SAMPLE' in html,
          "the sample renders only under ?sample=1, never as a live fallback")

    style = html[html.index("<style>"):html.index("</style>")]
    desktop = style.split("@media (max-width: 720px)")[0]
    small = []
    for m in re.finditer(r"font-size:\s*([\d.]+)(px|rem|em)", desktop):
        v, unit = float(m.group(1)), m.group(2)
        px = v * ROOT_PX if unit == "rem" else v
        if unit != "em" and px < 16:
            small.append(m.group(0))
    small += [m.group(0) for m in re.finditer(r'"font-size":\s*(?:narrow \? )?(\d+)', html) if int(m.group(1)) < 16]
    check(not small, f"no text below 16 px at 1080p (body {ROOT_PX} px) {small or ''}")
    tokens_end = style.index("* { box-sizing")
    raw = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", style[tokens_end:]) + re.findall(r"['\"]#[0-9a-fA-F]{3,8}['\"]", html[html.index("</style>"):])
    check(not raw, f"colours only from :root tokens {raw or ''}")
    check(not re.search(r"\b(Inter|Roboto|Arial)\b", style), "no Inter/Roboto/Arial body font")
    check("uppercase" not in style, "no all-caps labels")
    check("prefers-color-scheme: dark" in style and ':root[data-theme="dark"]' in style, "light and dark themes")
    check("prefers-reduced-motion" in style, "reduced motion honoured")
    tokens = style[:tokens_end].upper()
    dark = tokens[tokens.index(':ROOT[DATA-THEME="DARK"]'):]
    check(all(x in dark for x in ATLAS["dark"]), "dark theme carries the atlas navy, amber, teal and rollback tokens")
    light = tokens[:tokens.index("@MEDIA")]
    check(all(x in light for x in ATLAS["light"]), "light (default) theme carries the atlas paper tokens")
    tsz = [(m.group(1), float(m.group(2)) * ROOT_PX) for m in re.finditer(r"(--t-[\w-]+):\s*([\d.]+)rem", style)]
    check(len(tsz) >= 6 and all(px >= 16 for _, px in tsz), f"type tokens at 16 px or more {[n for n, px in tsz if px < 16] or ''}")
    check("box-shadow" not in style and "gradient" not in style, "no shadows, no gradients")

    sample = js_object(HERE / "sample-feed.js", "window.COACH_SAMPLE")
    check(set(sample["feed"]) == FEED_KEYS, "sample feed keeps the CONTRACT.md feed shape")
    check(all(k in sample for k in ("chain", "changes", "events", "prereg")), "sample carries chain, changes, events, prereg")
    check(any(c["decision"] == "ROLLED_BACK" for c in sample["changes"]), "sample has a rolled-back candidate")
    proof = js_object(HERE / "sample-proof.js", "window.COACH_SAMPLE_PROOF")
    nums = []

    def walk(x, path):
        if isinstance(x, bool):
            return
        if isinstance(x, (int, float)):
            nums.append(path)
        elif isinstance(x, dict):
            for k, v in x.items():
                walk(v, path + "." + k)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")
    walk(proof, "proof")
    check(not nums, f"proof skeleton holds no number {nums or ''}")
    ids = {c["id"] for c in sample["changes"]}
    check(proof["d6"]["candidate_id"] in ids, "D6 sample candidate exists in the sample ledger")


def browser():
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              shutil.which("msedge"), shutil.which("google-chrome"), shutil.which("chromium")):
        if p and os.path.exists(p):
            return p
    return None


def render(exe, query, size, prof):
    url = PAGE.as_uri() + query
    out = subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={prof}",
                          f"--window-size={size}", "--virtual-time-budget=3000", "--dump-dom", url],
                         capture_output=True, text=True, encoding="utf-8", timeout=90)
    return out.stdout


def attr(dom, name):
    m = re.search(rf'<html[^>]*\s{name}="([^"]*)"', dom)
    return m.group(1) if m else None


def visible(dom):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>", " ", dom, flags=re.S)))


def section(dom, sid):
    i = dom.find(f'id="{sid}"')
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", dom[i:i + 6000])) if i >= 0 else ""


def headless():
    exe = browser()
    if not exe:
        print("skip headless: no Edge or Chrome found")
        return
    prof = tempfile.mkdtemp(prefix="coach-dash-")
    sample = js_object(HERE / "sample-feed.js", "window.COACH_SAMPLE")
    lift = round(sample["feed"]["lock"]["lift_pp"], 2)
    hero = "+" + (str(int(lift)) if lift == int(lift) else str(lift))  # the sample's invented LOCK, as the page prints it
    try:
        for query, size in (("?sample=1&theme=light", "1920,1080"), ("?sample=1&theme=dark", "390,844"), ("", "1920,1080"),
                            ("?feed=no-such-feed.js&theme=light", "1920,1080"), ("?sample=1&theme=light&at=cand-c09&zoom=1", "1920,1080")):
            dom = render(exe, query, size, prof)
            tag = f"{query or 'live'} @ {size}"
            src = attr(dom, "data-rendered")
            want = ("empty",) if "feed=" in query else ("sample",) if "sample=1" in query else ("live", "empty")
            check(src in want, f"{tag}: rendered ({src}, expected {'/'.join(want)})")
            check(not attr(dom, "data-errors"), f"{tag}: no script error {attr(dom, 'data-errors') or ''}")
            check(attr(dom, "data-hscroll") == "0", f"{tag}: no sideways scroll")
            text = visible(dom)
            check(not re.search(r"\d\d:\d\dZ|T\d\d:\d\d:\d\d", text), f"{tag}: no UTC stamp on display")
            if query == "":
                check(attr(dom, "data-theme") == "light", f"{tag}: light theme by default (bright room)")
            if src == "empty":
                check(hero not in dom and "No champion yet" in dom, f"{tag}: no sample number on the live path")
                continue
            check("<svg" in section(dom, "staircase") or "<svg" in dom[dom.find('id="staircase"'):dom.find('id="live"')], f"{tag}: staircase drawn")
            if "zoom=1" in query:
                check(re.search(r'<article class="change[^"]*\bzoom\b[^"]*" id="cand-c09"', dom) is not None, f"{tag}: the card opens enlarged")
                continue
            if src == "sample":
                check(hero in section(dom, "lock"), f"{tag}: sample hero shows {hero} (the empty-state check can see it)")
                check(dom.count('<article class="change') == 11, f"{tag}: 11 change cards")
                check('class="rb-strip"' in dom and 'class="change ROLLED_BACK' in dom, f"{tag}: rolled-back cards carry the distinct state")
                check("INCONCLUSIVE" in section(dom, "d6") and "slot" in dom, f"{tag}: D6 shows the gate verdict and the bound slots")
                check(section(dom, "d7").count("order swapped") == 3, f"{tag}: D7 lists the judges")
                check("A/A noise band" in section(dom, "staircase"), f"{tag}: A/A band labelled")
                check(attr(dom, "data-kpi-unlabelled") == "0" and dom.count('class="nline') >= 8,
                      f"{tag}: every key number carries its n line ({attr(dom, 'data-kpi-unlabelled')} without)")
                lk = sample["lock"]
                check(f"n {lk['n']}" in section(dom, "lock") and f"seq {lk['seq']}" in section(dom, "lock")
                      and lk["decided_by"] in section(dom, "lock"), f"{tag}: LOCK shows n, its ledger line and decider")
                events = section(dom, "events")
                check("15:31" in events and "Madrid" in text, f"{tag}: times in Madrid time (LOCK 14:31Z shows 15:31)")
                rbs = visible(dom[dom.find('id="rollbacks"'):dom.find('id="log"')])  # the panel only
                check(all(f"{r['candidate_id']}" in rbs for r in sample["rollbacks"])
                      and rbs.count("decided by") == len(sample["rollbacks"]) and "gate@sample-watch" in rbs,
                      f"{tag}: every rollback listed with its own decided_by")
                cs = sample["cites"]
                check(f"{cs['resolved']} ÷ {cs['cited']}" in section(dom, "cites") and "agent, turn 7" in text,
                      f"{tag}: quotes resolved {cs['resolved']} ÷ {cs['cited']}, each with its speaker role")
                check(f"{sample['regressions']['pinned']} regression cases" in section(dom, "regressions"),
                      f"{tag}: pinned regression-case count shown")
    finally:
        shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    static()
    if "--static" not in sys.argv:
        headless()
    print(f"\n{'PASS' if not fails else 'FAIL'}: {len(fails)} failed")
    sys.exit(1 if fails else 0)
