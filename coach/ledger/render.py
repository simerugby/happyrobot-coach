"""Everything derived from the ledger: the dashboard feed, CHANGELOG.md and the dashboard data file.

The feed and the change log read only the ledger; the dashboard data also resolves cited quotes against
the stored transcripts (coach.ledger.cites). No number is computed except counts of lines: every rate,
band, k, m, L and lift is copied from the line that recorded it, and a twin-screen count is its rate times
its n only when that product is a whole number. Public-safe numbers (PANEL-SIM 2026-11-28, C-09, C-13): a
share prints only beside its count, the twin screen and a twin LOCK claim no lift, the A/A guard reads in
net discordant pairs, and Claude's own prediction (repair, lift pp) is never printed. Times stay UTC in the ledger and are
shown in Madrid time (CET/CEST, EU summer-time rule, no tz database needed).
"""
import datetime as _dt
import json
import os
import pathlib
import time

from coach import contracts as C
from coach.ledger import cites as _cites
from coach.ledger.chain import GENESIS, LedgerError, _hash, _scan, default_path, read, record_errors

DATA_VAR = "window.COACH_DATA = "
_Z95 = 1.645  # coach.gate.gate.Z95, the default per-archetype guard coefficient (a test pins the two equal)
_LINT_OUT = ("REJECTED_LINT", "PROPOSED_ONLY")


def _last_sunday(year, month):
    d = _dt.date(year, month, 31)  # March and October both end on the 31st
    return d - _dt.timedelta(days=(d.weekday() + 1) % 7)


def madrid(ts):
    """A UTC ISO stamp as an aware datetime in Madrid time: UTC+2 from the last Sunday of March 01:00 UTC
    to the last Sunday of October 01:00 UTC, else UTC+1."""
    t = _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(_dt.timezone.utc)
    on, off = (_dt.datetime.combine(_last_sunday(t.year, m), _dt.time(1), _dt.timezone.utc) for m in (3, 10))
    return t.astimezone(_dt.timezone(_dt.timedelta(hours=2 if on <= t < off else 1)))


def madrid_label(ts):
    return f"{madrid(ts):%Y-%m-%d %H:%M} Madrid"


def _block_ids(lint):
    return [x["id"] for x in lint or [] if x.get("severity") == "block"]


def _fold(recs):
    """Replay the ledger into the state the feed and the change log show."""
    s = {"prereg": None, "prereg_seq": None, "metric": None, "aa": None, "steps": [], "cands": {},
         "production": None, "live": None, "lock": None, "rates": {}, "events": [], "step_n": [], "keeps": []}
    for r in recs:
        k, cid = r["kind"], r.get("candidate_id")
        c = None
        if cid and k in ("CANDIDATE", "VERDICT", "ROLLBACK"):
            c = s["cands"].setdefault(cid, {"id": cid, "first_seq": r["seq"], "ts": r["ts"], "card": None,
                                             "decision": None, "reason": None, "verdict": None, "planted": False,
                                             "lint_out": False, "screened": False, "gated": False,
                                             "kept": False, "lines": []})
            c["seq"] = r["seq"]
            c["lines"].append(r["seq"])
        if "production" in r:
            s["production"] = r["production"]
        if k == "PREREG":
            s["prereg"], s["prereg_seq"], s["metric"] = r["prereg"], r["seq"], r["prereg"]["metric"]
        elif k == "METRIC_CHANGE":
            s["metric"] = r["metric"]
        elif k == "AA":  # a re-run A/A (after a metric change) replaces the baseline it measured
            s["aa"] = r
            s["rates"][r["candidate_id"]] = r["rates"]
            src = {"seq": r["seq"], "pairs": r["aa"]["pairs"]}
            if not s["steps"]:
                s["steps"].append({"step": 0, "champion_id": r["candidate_id"], "label": r["candidate_id"],
                                   "select_rate": r["rates"]["select"], "lock_rate": None, "ts": r["ts"]})
                s["step_n"].append(src)
            elif s["steps"][0]["champion_id"] == r["candidate_id"]:
                s["steps"][0].update(select_rate=r["rates"]["select"], ts=r["ts"])
                s["step_n"][0] = src
        elif k == "CANDIDATE":
            for f in ("card", "diff", "lint", "screen", "proposer", "parent"):
                if f in r:
                    c[f] = r[f]
            c["screened"] |= "screen" in r
            d = r.get("decision")
            if d == "PLANTED":
                c["planted"] = True
            elif d:
                c["decision"] = d
                c["lint_out"] |= d in _LINT_OUT
                ids = _block_ids(r.get("lint"))
                c["reason"] = "no_finalist" if d == "NO_FINALIST" else (f"lint:{ids[0]}" if ids else None)
        elif k == "VERDICT":
            v = r["verdict"]
            c["verdict"], c["gated"] = v, True
            if v["decision"] == "CONTINUE":
                s["live"] = {"candidate_id": cid, "k": v["k"], "m": v["m"], "L": v["L"], "pairs": v["pairs"],
                             "n_max": r.get("n_max", s["prereg"]["n_max"] if s["prereg"] else 0)}
            else:
                if s["live"] and s["live"]["candidate_id"] == cid:
                    s["live"] = None
                c.update(decision=r["decision"], reason=v["reason"], verdict_rec=r)
                if r["decision"] == "KEPT":
                    c["kept"] = True
                    s["keeps"].append(r)
                    s["rates"][cid] = r["rates"]
                    s["step_n"].append({"seq": r["seq"], "pairs": v["pairs"]})
                    mode = (c["card"] or {}).get("mode")
                    s["steps"].append({"step": len(s["steps"]), "champion_id": cid,
                                       "label": r.get("label") or (f"{cid} · {mode}" if mode else cid),
                                       "select_rate": r["rates"]["select"], "lock_rate": None, "ts": r["ts"]})
        elif k == "ROLLBACK":
            c.update(decision="ROLLED_BACK", reason=r["reason"], rollback=r)
            if r.get("verdict"):
                c["verdict"] = r["verdict"]
            back = [i for i, st in enumerate(s["steps"]) if st["champion_id"] == r["parent"]]
            if back:
                s["step_n"].append({"seq": r["seq"], "pairs": s["step_n"][back[0]]["pairs"]})
                back = [s["steps"][back[0]]]
                s["steps"].append({"step": len(s["steps"]), "champion_id": r["parent"],
                                   "label": f"rollback {cid} ({r['reason']})",
                                   "select_rate": back[0]["select_rate"], "lock_rate": None, "ts": r["ts"]})
            s["events"].append(r)
        elif k == "LOCK":
            s["lock"] = r
            for st in s["steps"]:
                if st["champion_id"] == cid and not st["label"].startswith("rollback") and "rate" in r["lock"]:
                    st["lock_rate"] = r["lock"]["rate"]
            if s["steps"] and "v0_rate" in r["lock"]:
                s["steps"][0]["lock_rate"] = r["lock"]["v0_rate"]
            s["events"].append(r)
        else:
            s["events"].append(r)
    return s


def _need(recs):
    if not any(r["kind"] == "PREREG" for r in recs) or not any(r["kind"] == "AA" for r in recs):
        raise LedgerError("the feed starts after the PREREG and AA lines")


def _feed_from(recs, s):
    _need(recs)
    last = recs[-1]
    champ = s["steps"][-1]["champion_id"]
    v0 = s["rates"][s["steps"][0]["champion_id"]]["per_arch"]
    cr = s["rates"].get(champ, s["aa"]["rates"])["per_arch"]
    cands = list(s["cands"].values())
    lock = s["lock"]["lock"] if s["lock"] else None
    out = {
        "meta": {"metric": s["metric"], "prereg_hash": C.canonical_hash(s["prereg"]), "tier": last["tier"],
                 "engine": last["engine"], "updated": last["ts"]},
        "aa_band": dict(s["aa"]["band"]),
        "staircase": [dict(st) for st in s["steps"]],
        "candidates": [{"id": c["id"], "mode": (c["card"] or {}).get("mode", "?"), "decision": c["decision"],
                        "reason": c["reason"], "k": (c["verdict"] or {}).get("k", 0),
                        "m": (c["verdict"] or {}).get("m", 0), "L": (c["verdict"] or {}).get("L", 0),
                        "ledger_seq": c["seq"]} for c in cands],
        "archetype_grid": [{"archetype": a, "champion": cr[a], "v0": v0[a]} for a in v0 if a in cr],
        "funnel": {"proposed": sum(1 for c in cands if c["card"] is not None),
                   "lint_pass": sum(1 for c in cands if c["card"] is not None and not c["lint_out"]),
                   "screened": sum(c["screened"] for c in cands), "gated": sum(c["gated"] for c in cands),
                   "kept": sum(c["kept"] for c in cands)},
        "production": dict(s["production"]),
        "live": dict(s["live"]) if s["live"] else None,
        "lock": {"lift_pp": lock["lift_pp"], "ci": list(lock["ci"]), "n": lock["n"]} if lock else None,
    }
    C.validate("Feed", out)
    return out


def feed(path=None):
    """The dashboard feed (frozen `Feed` shape) of a verified ledger."""
    recs = read(path)
    return _feed_from(recs, _fold(recs))


# ------------------------------------------------------------------ text helpers
def _para_text(p):
    out = []
    for ch in p.get("children") or []:
        if ch.get("type") == "variable":
            out.append(f"⟦var:{ch.get('group_id')}/{ch.get('variable_id')}⟧")
        else:
            out.append(ch.get("text", ""))
    return "".join(out)


def as_text(x):
    """A diff side (str or Paragraph[]) as plain text, variables shown as chips."""
    if isinstance(x, str):
        return x
    return "\n".join(_para_text(p) for p in x or [] if isinstance(p, dict))


def _inline(x):
    return " ".join(str(x).replace("`", "'").split())


def _fence(text):
    run, best = 0, 0
    for ch in text:
        run = run + 1 if ch == "~" else 0
        best = max(best, run)
    return "~" * max(3, best + 1)


def _g(x):
    return f"{x:g}" if isinstance(x, (int, float)) else str(x)


def _pct(x):
    return f"{100 * x:.1f}%"


def _count(rate, n):
    """rate*n as an int when it is a whole count (rates are stored rounded to 4 places), else None."""
    if not isinstance(n, int) or n <= 0 or not isinstance(rate, (int, float)):
        return None
    x = rate * n
    return int(round(x)) if abs(x - round(x)) < 0.01 else None


def _card_head(card):
    cause = f"cause `{_inline(card['cause'])}`"
    t = card.get("tagged")
    if isinstance(t, dict) and isinstance(t.get("k"), int) and isinstance(t.get("n"), int):
        return f"**What the lost calls showed** ({cause}, {t['k']} of {t['n']} tagged agent-fault losses):"
    return (f"**What the lost calls showed** ({cause}; the most common cause among tagged agent-fault losses, "
            "count not recorded):")


def _screen_line(sc):
    parts = []
    if "twin" in sc:
        tw = sc["twin"]
        k = _count(tw["repair"], tw["n"])
        got = (f"{k} of {tw['n']} tagged losses sold on twin replay" if k is not None
               else f"twin replay sold at rate {_g(tw['repair'])} over {tw['n']} replays of tagged losses")
        kp = _count(tw["placebo"], tw.get("placebo_n"))
        plac = (f"placebo {kp} of {tw['placebo_n']}" if kp is not None
                else f"placebo rate {_g(tw['placebo'])} over {tw['placebo_n']}" if tw.get("placebo_n")
                else "placebo count not recorded")
        parts.append(f"{got} ({plac}); twin screen only, no lift claimed")
    if "platform" in sc:
        parts.append(f"platform passed {_g(sc['platform']['passed'])} vs placebo "
                     f"{_g(sc['platform']['placebo_passed'])} ({sc['platform']['reps']} reps)")
    return "**Screen:** " + "; ".join(parts) + "."


def _aa_line(aa):
    c, q = aa["band"]["hi"], list((aa["aa"].get("q95_net") or {}).values())
    src = ("default floor; this A/A measured nothing wider" if all(abs(x - _Z95) < 1e-9 for x in q)
           else "measured on this A/A (largest buyer-type value)")
    n = aa["aa"]["pairs"]
    return (f"A/A guard, in net discordant pairs: a buyer type fails when the candidate's losses minus wins over "
            f"its m discordant pairs exceed {_g(c)}·√m ({src}; {n} A/A pairs, rho {_g(aa['aa']['rho'])}). "
            f"`{aa['candidate_id']}` sells {_pct(aa['rates']['select'])} of {n} A/A calls on SELECT.")


def _verdict_line(v, rec):
    bits = [f"k={v['k']} of m={v['m']} discordant pairs", f"L={_g(v['L'])} (keep at {C.L_KEEP})",
            f"{v['pairs']} pairs"]
    if v.get("reason"):
        bits.append(f"reason `{v['reason']}`")
    if v.get("per_arch"):
        bits.append("per archetype " + ", ".join(f"{a} net {_g(x['net'])} vs bound {_g(x['bound'])}"
                                                  for a, x in sorted(v["per_arch"].items())))
    if v.get("rev_ci"):
        bits.append(f"revenue CI [{', '.join(_g(x) for x in v['rev_ci'])}]")
    bits.append(f"regression flips {v['reg_flips']}")
    if rec and rec.get("day_false_keep_bound") is not None:
        bits.append(f"day-wide false-keep bound {_g(rec['day_false_keep_bound'])}")
    return "; ".join(bits)


# ------------------------------------------------------------------ CHANGELOG.md
def _linked_prefix(recs):
    """The records before the first one that is invalid for its kind or breaks the chain."""
    out, prev = [], GENESIS
    for i, r in enumerate(recs):
        if r.get("seq") != i or r.get("prev_hash") != prev or r.get("hash") != _hash(r) or record_errors(r):
            break
        out.append(r)
        prev = r["hash"]
    return out


def changelog(path=None):
    """CHANGELOG.md rendered from the ledger lines alone, in ledger order. A ledger that does not
    verify renders a warning and only the lines before its first broken one."""
    recs, errs = _scan(path or default_path())
    if errs:
        recs = _linked_prefix(recs)
    s = _fold(recs)
    out = []
    if errs:
        out += [f"> WARNING: ledger chain does not verify ({len(errs)} errors; first: {_inline(errs[0])}). "
                f"Only the {len(recs)} lines before the first broken one are shown, and nothing below is "
                "evidence until the chain verifies.", ""]
    out += ["# CHANGELOG", "",
            f"Rendered from the ledger alone: {len(recs)} lines"
            + (f", chain verified, head `{recs[-1]['hash'][:12]}`" if recs and not errs else "")
            + ". Claude proposed; code decided.", ""]
    if s["prereg"]:
        pr = s["prereg"]
        out += [f"Pre-registered (seq {s['prereg_seq']}, `{C.canonical_hash(pr)[:12]}`): metric `{pr['metric']}`, "
                f"n_max {pr['n_max']}, K {pr['K']}, caps {'/'.join(map(str, pr['caps']))}, L_keep {pr['L_keep']}, "
                f"adversaries {', '.join(pr['adversary_models'])}.", ""]
    if s["aa"]:
        aa = s["aa"]
        out += [_aa_line(aa), ""]
    for n, c in enumerate(s["cands"].values(), 1):
        card = c["card"] or {}
        op = card.get("op") or {}
        tag = " · PLANTED (disclosed seeded defect)" if c["planted"] else ""
        out += [f"## {n}. `{_inline(c['id'])}` {_inline(card.get('mode', '?'))} · {op.get('op', '?')}"
                f" — {c['decision'] or 'PENDING'}{tag}", ""]
        meta = [f"seq {', '.join(map(str, c['lines']))}", madrid_label(c["ts"])]
        if c.get("proposer"):
            meta.append(f"proposed by {_inline(c['proposer'])}")
        vr, rb = c.get("verdict_rec"), c.get("rollback")
        if rb and vr and vr.get("decision") == "KEPT":
            meta.append(f"kept by {vr['decided_by']}")
        if rb or vr:
            meta.append(f"decided by {(rb or vr)['decided_by']}")
        out += ["*" + " · ".join(meta) + "*", ""]
        if card:
            out += [_card_head(card), ""]
            for q in card["cited"]:
                lines = str(q["quote"]).split("\n")
                out.append(f"> “{lines[0]}")
                out += [f"> {ln}" for ln in lines[1:]]
                out[-1] += f"” — `{_inline(q['req_id'])}:{q['i']}` ({_inline(q['archetype'])})"
                out.append(">")
            if out[-1] == ">":
                out.pop()
            out.append("")
        if c.get("diff"):
            d = c["diff"]
            before, after = as_text(d["before"]), as_text(d["after"])
            fence = _fence(before + after)
            idx = f" ¶{op['index']}" if "index" in op else ""
            out += [f"**Edit** ({op.get('op', '?')}{idx}, {d['words_delta']:+d} words):", "", fence + "diff"]
            out += [f"- {ln}" for ln in before.split("\n")] if before else []
            out += [f"+ {ln}" for ln in after.split("\n")] if after else []
            out += [fence, ""]
        if "lint" in c:
            blocks = _block_ids(c["lint"])
            out.append(f"**Lint:** {'blocked by ' + ', '.join(f'`{b}`' for b in blocks) if blocks else 'clean'}"
                       f" ({len(c['lint'])} findings).")
        if c.get("screen"):
            out.append(_screen_line(c["screen"]))
        dec = c["decision"] or "PENDING"
        if c.get("verdict_rec"):
            out.append(f"**Gate: {c['verdict_rec']['decision']}** — "
                       f"{_verdict_line(c['verdict_rec']['verdict'], c['verdict_rec'])}.")
        elif c["verdict"] and c["verdict"]["decision"] == "CONTINUE":
            out.append(f"**Gate: running** — {_verdict_line(c['verdict'], None)}.")
        if c.get("rollback"):
            rb = c["rollback"]
            line = (f"**Rolled back** at seq {rb['seq']} ({madrid_label(rb['ts'])}) to `{_inline(rb['parent'])}`, "
                    f"reason `{rb['reason']}`, decided by {rb['decided_by']}")
            out.append(line + (f" — {_verdict_line(rb['verdict'], None)}." if rb.get("verdict") else "."))
        out += [f"**Decision: {dec}**" + (f", reason `{c['reason']}`" if c["reason"] else "") + ".", ""]
    if s["events"]:
        out += ["## Timeline", ""]
        for r in s["events"]:
            out.append(f"- seq {r['seq']} · {madrid_label(r['ts'])} · **{r['kind']}** " + _event_text(r))
        out.append("")
    return "\n".join(out)


def _event_text(r):
    k = r["kind"]
    if k == "LOCK":
        lk = r["lock"]
        if r.get("engine") == "twin":
            rates = (f"sells {_pct(lk['rate'])} vs v0 {_pct(lk['v0_rate'])} of n {lk['n']}"
                     if "rate" in lk and "v0_rate" in lk else f"n {lk['n']}")
            return f"`{_inline(r['candidate_id'])}` vs v0 on the twin: {rates}; twin simulation only, no lift claimed"
        return (f"`{_inline(r['candidate_id'])}` vs v0: {_g(lk['lift_pp'])} pp, CI [{_g(lk['ci'][0])}, "
                f"{_g(lk['ci'][1])}], n {lk['n']}" + (f", rate {_pct(lk['rate'])}" if "rate" in lk else ""))
    if k in ("PROMOTE", "FREEZE"):
        p = r["production"]
        return (f"`{_inline(r.get('candidate_id', p['main_id']))}`: production `{_inline(p['main_id'])}` at "
                f"{_g(p['pct'])}%, experiment {'on' if p['experiment_active'] else 'off'}")
    if k == "ROLLBACK":
        return f"`{_inline(r['candidate_id'])}` back to `{_inline(r['parent'])}`, reason `{r['reason']}`"
    if k == "METRIC_CHANGE":
        return f"metric now `{r['metric']}`: {_inline(r['note'])}"
    if k == "ENV_EVENT":
        return f"`{_inline(r['event'])}`: {_inline(r['note'])}"
    return _inline(r.get("note", ""))


# ------------------------------------------------------------------ dashboard data
def dashboard_data(path=None):
    """The one object the dashboard renders: the frozen feed plus the change log, chain status, every
    rollback and the LOCK with their own lines, cited quotes resolved against the transcripts beside the
    ledger, each staircase step's n and source line, and the regression cases the keeps pinned."""
    path = pathlib.Path(path or default_path())
    recs, errs = _scan(path)
    s = _fold(recs) if not errs else None
    data = {"chain": {"ok": not errs, "n": len(recs), "head": recs[-1]["hash"] if recs and not errs else None,
                      "errors": errs[:5]}, "feed": None, "changes": [], "events": [], "status": "ok",
            "rollbacks": [], "lock": None, "staircase_n": [], "cites": {"cited": 0, "resolved": 0},
            "regressions": {"pinned": 0, "keeps": 0, "by": []}}
    if errs:
        data["status"] = "chain does not verify"
        return data
    try:
        data["feed"] = _feed_from(recs, s)
    except (LedgerError, C.ContractError) as e:
        data["status"] = str(e)
    tdir, all_cites = _cites.transcripts_dir(path), []
    for c in s["cands"].values():
        vr, rb = c.get("verdict_rec"), c.get("rollback")
        cc = [{k: x[k] for k in ("req_id", "i", "quote", "archetype", "role", "status")} for x in _cites.resolve(
            [{"seq": c["seq"], "candidate_id": c["id"], "card": c["card"]}], tdir)]
        all_cites += cc
        data["changes"].append({
            "id": c["id"], "seq": c["seq"], "lines": c["lines"], "ts": c["ts"], "card": c["card"],
            "diff": {"before": as_text(c["diff"]["before"]), "after": as_text(c["diff"]["after"]),
                     "words_delta": c["diff"]["words_delta"]} if c.get("diff") else None,
            "lint": c.get("lint"), "screen": c.get("screen"), "proposer": c.get("proposer"),
            "parent": c.get("parent"), "planted": c["planted"], "decision": c["decision"], "reason": c["reason"],
            "verdict": c["verdict"], "decided_by": (rb or vr or {}).get("decided_by"), "cites": cc,
            "kept_by": vr["decided_by"] if vr and vr.get("decision") == "KEPT" else None,
            "day_false_keep_bound": (vr or {}).get("day_false_keep_bound"), "rates": (vr or {}).get("rates"),
            "rollback": {"seq": rb["seq"], "ts": rb["ts"], "parent": rb["parent"], "reason": rb["reason"],
                         "decided_by": rb["decided_by"]} if rb else None})
        if c["decision"] == "ROLLED_BACK":
            line = rb or vr
            data["rollbacks"].append({
                "candidate_id": c["id"], "where": "production" if rb else "gate", "seq": line["seq"],
                "kind": line["kind"], "ts": line["ts"], "decided_by": line["decided_by"],
                "reason": rb["reason"] if rb else vr["verdict"]["reason"], "parent": line.get("parent"),
                "planted": c["planted"], "cites": cc})
    data["rollbacks"].sort(key=lambda x: x["seq"])
    data["cites"] = _cites.summary(all_cites)
    data["staircase_n"] = [dict(x) for x in s["step_n"]]
    if s["lock"]:
        lk = s["lock"]
        data["lock"] = dict(lk["lock"], seq=lk["seq"], ts=lk["ts"], candidate_id=lk["candidate_id"],
                            decided_by=lk["decided_by"])
    pins = [(r["candidate_id"], r["seq"], r.get("pinned") or []) for r in s["keeps"]]
    data["regressions"] = {"pinned": len({p for _, _, ps in pins for p in ps}), "keeps": len(pins),
                           "by": [{"candidate_id": cid, "seq": seq, "n": len(ps)} for cid, seq, ps in pins]}
    data["events"] = [{"seq": r["seq"], "ts": r["ts"], "kind": r["kind"], "text": _event_text(r)}
                      for r in s["events"]]
    if s["prereg"]:
        data["prereg"] = {k: s["prereg"][k] for k in ("metric", "n_max", "K", "caps", "adversary_models", "L_keep")}
    if s["aa"]:
        data["aa"] = {"pairs": s["aa"]["aa"]["pairs"], "rho": s["aa"]["aa"]["rho"]}
    return data


def _atomic_write(path, text):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    for i in range(20):  # a browser reading the old file can hold it briefly on Windows
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (i + 1))
    os.replace(tmp, path)


def data_js(data, var=DATA_VAR):
    return var + json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + ";\n"


def write_outputs(path=None, out_dir=None):
    """Rewrite feed.json, feed.js (for the file:// dashboard) and CHANGELOG.md beside the ledger."""
    path = pathlib.Path(path or default_path())
    out = pathlib.Path(out_dir) if out_dir else path.parent
    out.mkdir(parents=True, exist_ok=True)
    data = dashboard_data(path)
    if data["feed"] is not None:
        _atomic_write(out / "feed.json", json.dumps(data["feed"], ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    elif (out / "feed.json").exists():
        os.remove(out / "feed.json")  # a stale feed would show numbers the ledger no longer backs
    _atomic_write(out / "feed.js", data_js(data))
    _atomic_write(out / "CHANGELOG.md", changelog(path))
    return data
