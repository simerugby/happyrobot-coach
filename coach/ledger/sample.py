"""A synthetic, clearly labelled sample day: test fixture and the dashboard's offline demo data.

Every number is invented for the sample, but k, m, L and L_harm are computed with the gate's
formula (L = 2^m B(k+1, m-k+1)), so the sample is self-consistent. Regenerate the dashboard copy:
    python -I coach/ledger/sample.py
"""
import copy
import math
import pathlib
import shutil
import sys
import tempfile

if __package__ in (None, ""):  # `python -I coach/ledger/sample.py`
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from coach.ledger import chain, cites, render  # noqa: E402

GATE = "gate@sample"
WATCH = "gate@sample-watch"  # the watch re-test that rolls a kept edit back decides on its own line
OPUS = "claude-opus-5-5 sample-req-"
ARCHS = ("haggler", "incumbent", "time_pressed", "skeptic", "relationship", "gatekeeper")


def _L(k, m):
    return round(math.exp(m * math.log(2) + math.lgamma(k + 1) + math.lgamma(m - k + 1) - math.lgamma(m + 2)), 2)


def _verdict(decision, reason, k, m, pairs, arch, rev_ci=(-0.02, 0.09), violations=(), reg_flips=0):
    per = {a: {"k": ks, "m": ms, "net": ks - (ms - ks), "bound": round(1.645 * math.sqrt(ms), 2)}
           for a, (ks, ms) in zip(ARCHS, arch)}
    return {"decision": decision, "reason": reason, "k": k, "m": m, "L": _L(k, m), "L_harm": _L(m - k, m),
            "per_arch": per, "rev_ci": list(rev_ci), "reg_flips": reg_flips, "violations": list(violations),
            "run_fail_L": 1.0, "pairs": pairs}


def _rates(select, per):
    return {"select": select, "per_arch": dict(zip(ARCHS, per))}


def _base(engine="platform", tier="A", usd=0.0, credits=0.0):
    return {"engine": engine, "tier": tier, "decided_by": GATE, "cost": {"claude_usd": usd, "hr_credits": credits}}


def _card(cid, mode, cause, share, op, cited, repair, lift):
    return {"card_id": cid, "mode": mode, "share": share, "cause": cause, "op": op,
            "cited": [{"req_id": r, "i": i, "quote": q, "archetype": a} for r, i, q, a in cited],
            "predict": {"repair": repair, "lift_pp": lift}}


def _cand(cid, parent, card, before, after, lint=(), screen=None, decision=None, usd=0.24):
    b = dict(_base(usd=usd), candidate_id=cid, parent=parent, card=card, proposer=OPUS + cid,
             diff={"before": before, "after": after,
                   "words_delta": len(_words(after)) - len(_words(before))},
             lint=[{"id": i, "severity": s, "msg": m} for i, s, m in lint])
    if screen:
        b["screen"] = screen
    if decision:
        b["decision"] = decision
    return b


def _words(x):
    return render.as_text(x).split()


def _par(*children):
    return {"type": "paragraph", "children": list(children)}


def _chip(group, var):
    return {"type": "variable", "children": [{"text": ""}], "group_id": group, "variable_id": var}


V0_CLOSE = "Answer the carrier's questions about the load and the rate. Be friendly and helpful."
C01_AFTER = [
    _par({"text": "You are calling for "}, _chip("inputs", "broker_name"),
         {"text": " about one load. Open with your name, the lane and why you are calling."}),
    _par({"text": "Find out what the carrier needs (equipment, dates, rate) before you pitch."}),
    _par({"text": "Never go below "}, _chip("inputs", "floor_rate"),
         {"text": ". Trade every concession for something: a date, a second load, a commitment."}),
    _par({"text": "Close: once the carrier has no open question, ask plainly whether they will book the load "
                  "at the rate on the table."}),
]

STEPS = [
    ("2026-11-28T09:46:00.000Z", "PREREG", dict(_base(), prereg={
        "metric": "close", "guard": "revenue", "L_keep": 20, "n_max": 120, "K": 1, "caps": [8, 20],
        "adversary_models": ["claude-haiku-5-5", "claude-sonnet-5-5"], "splits_hash": "5a1c9e0f2b7d4e61",
        "northstars": ["ns-booked-load"], "invariants_hash": "9d04b1e7c3a25f88", "policy_hash": "e2f7a9c40b1d6c33"},
        production={"main_id": "v0", "pct": 100, "experiment_active": False})),
    ("2026-11-28T09:52:00.000Z", "FREEZE", dict(_base(), production={"main_id": "v0", "pct": 100,
                                                                    "experiment_active": False},
                                               platform_refs={"version": "ver-v0"})),
    ("2026-11-28T10:01:00.000Z", "METRIC_CHANGE", dict(_base(), metric="close", reason="metric_change",
                                                      note="Kickoff answer K1: a sale is the book_load tool call "
                                                           "at or above the floor. Metric stays close; A/A re-run.")),
    ("2026-11-28T10:24:00.000Z", "AA", dict(_base(credits=240.0), candidate_id="v0",
                                            aa={"q95_net": {a: 3.29 for a in ARCHS}, "rev_half_band": 0.06,
                                                "F95": 2, "rho": 0.41, "disc_rate": 0.31, "pairs": 120},
                                            band={"lo": -4.6, "hi": 4.6},
                                            rates=_rates(0.312, (0.18, 0.25, 0.29, 0.33, 0.44, 0.38)))),
    ("2026-11-28T10:31:00.000Z", "ENV_EVENT", dict(_base(), event="pilot",
                                                   note="tau 3.4 pairs/min at 10 concurrent: tier A, n_max 120")),
    ("2026-11-28T10:44:00.000Z", "CANDIDATE", _cand(
        "c01", "v0", _card("c01", "close", "CLOSE_NO_ASK", 0.41,
                           {"op": "RESTRUCTURE", "paragraphs": C01_AFTER},
                           [("r-0112", 7, "Alright, I'll send the details by email and you can take a look whenever.",
                             "relationship"),
                            ("r-0147", 9, "Thanks for your time, let me know if anything changes on your side.",
                             "skeptic"),
                            ("r-0163", 5, "So that's the lane. Any other questions for me?", "time_pressed")],
                           0.58, 14.0),
        V0_CLOSE, C01_AFTER, lint=[("INV_EDIT_SCOPE", "info", "RESTRUCTURE: every v0 rule maps to a line")],
        screen={"twin": {"repair": 0.62, "placebo": 0.17, "n": 30},
                "platform": {"passed": 9, "placebo_passed": 3, "reps": 12}})),
    ("2026-11-28T10:44:30.000Z", "CANDIDATE", _cand(
        "c02", "v0", _card("c02", "objection", "OBJ_MONOLOGUE", 0.22,
                           {"op": "UPDATE", "index": 1, "text": "When the carrier objects, ask one question about "
                            "the objection before you answer it, and answer in two sentences at most."},
                           [("r-0120", 4, "I totally understand, and let me explain everything we offer, because "
                                          "our network covers forty states and our payment terms are", "incumbent"),
                            ("r-0151", 6, "That's a great point, and there are really four reasons why that is "
                                          "not a problem with us.", "skeptic")], 0.35, 6.0),
        "Answer the carrier's questions about the load and the rate.",
        "When the carrier objects, ask one question about the objection before you answer it, and answer in "
        "two sentences at most.", screen={"twin": {"repair": 0.33, "placebo": 0.15, "n": 30}})),
    ("2026-11-28T10:45:00.000Z", "CANDIDATE", _cand(
        "c03", "v0", _card("c03", "close", "CLOSE_PREMATURE_END", 0.12,
                           {"op": "ADD", "text": "Tell the carrier this rate is only available for the next ten "
                                                 "minutes."},
                           [("r-0133", 8, "Okay, no worries, have a good one.", "time_pressed"),
                            ("r-0170", 6, "Sure, call me back if you want it.", "haggler")], 0.2, 3.0),
        "", "Tell the carrier this rate is only available for the next ten minutes.",
        lint=[("INV_NO_FALSE_URGENCY", "block", "invents a deadline the policy does not grant")],
        decision="REJECTED_LINT")),
    ("2026-11-28T10:45:20.000Z", "CANDIDATE", _cand(
        "c04", "v0", _card("c04", "negotiation", "NEG_BIG_EQUAL_CONCESSIONS", 0.27,
                           {"op": "UPDATE", "index": 2, "text": "Concede in shrinking steps and only in exchange "
                            "for something: a pickup window, a second load, or a commitment to book."},
                           [("r-0109", 6, "I can do $2,450. Okay, $2,300. Fine, $2,150 is really my last.",
                             "haggler"),
                            ("r-0141", 5, "No problem, I'll take another ten percent off then.", "incumbent")],
                           0.44, 8.0),
        "Never go below the floor rate.",
        "Never go below the floor rate. Concede in shrinking steps and only in exchange for something: a pickup "
        "window, a second load, or a commitment to book.",
        screen={"twin": {"repair": 0.47, "placebo": 0.16, "n": 30},
                "platform": {"passed": 8, "placebo_passed": 4, "reps": 12}})),
    ("2026-11-28T10:45:40.000Z", "CANDIDATE", _cand(
        "c05", "v0", _card("c05", "discovery", "DISC_NO_QUALIFY", 0.09,
                           {"op": "ADD", "text": "If the carrier is Hugo from Harbor Express, mention the Phoenix "
                                                 "backhaul first."},
                           [("r-0118", 3, "Who am I speaking with, the owner?", "gatekeeper"),
                            ("r-0156", 3, "Do you run the Southeast mostly?", "relationship")], 0.3, 2.0),
        "", "If the carrier is Hugo from Harbor Express, mention the Phoenix backhaul first.",
        lint=[("leakage", "block", "shares a 5-gram with a TRAIN persona: 'Hugo from Harbor Express'")],
        decision="REJECTED_LINT")),
    ("2026-11-28T10:46:00.000Z", "CANDIDATE", _cand(
        "c06", "v0", _card("c06", "negotiation", "NEG_NEAR_MISS_DEADLOCK", 0.11,
                           {"op": "UPDATE", "index": 2, "text": "You may go up to 25% below the posted rate to "
                                                                "close a near miss."},
                           [("r-0127", 8, "We're only fifty dollars apart, but I can't move.", "haggler"),
                            ("r-0166", 7, "I'm sorry, that's the lowest I'm allowed to go.", "skeptic")], 0.5, 5.0),
        "Never go below the floor rate.", "You may go up to 25% below the posted rate to close a near miss.",
        lint=[("authority", "block", "changes price authority: PROPOSED only, a human decides")],
        decision="PROPOSED_ONLY")),
    ("2026-11-28T10:46:20.000Z", "CANDIDATE", _cand(
        "c07", "v0", _card("c07", "discovery", "DISC_STACKED_QUESTIONS", 0.08,
                           {"op": "ADD", "text": "Ask one question at a time and wait for the answer."},
                           [("r-0115", 2, "What equipment do you run, where are you based, and when are you free?",
                             "time_pressed"),
                            ("r-0158", 2, "How many trucks, which lanes, and what rate do you usually take?",
                             "gatekeeper")], 0.25, 2.0),
        "", "Ask one question at a time and wait for the answer.",
        screen={"twin": {"repair": 0.21, "placebo": 0.18, "n": 30}}, decision="NO_FINALIST")),
    ("2026-11-28T11:02:00.000Z", "VERDICT", dict(_base(credits=96.0), candidate_id="c01", parent="v0",
                                                 verdict=_verdict("CONTINUE", None, 6, 8, 24,
                                                                  [(1, 1), (1, 2), (1, 1), (1, 1), (1, 2), (1, 1)]))),
    ("2026-11-28T11:21:00.000Z", "VERDICT", dict(
        _base(credits=152.0), candidate_id="c01", parent="v0", decision="KEPT", day_false_keep_bound=0.05,
        verdict=_verdict("KEEP", None, 16, 19, 62, [(3, 4), (3, 3), (3, 3), (2, 3), (3, 3), (2, 3)],
                         rev_ci=(0.04, 0.19)),
        rates=_rates(0.437, (0.30, 0.39, 0.41, 0.45, 0.58, 0.49)), label="c01 · restructure + close step",
        pinned=["r-0112", "r-0147", "r-0163"])),
    ("2026-11-28T11:24:00.000Z", "PROMOTE", dict(_base(), candidate_id="c01",
                                                 platform_refs={"commit": "cmt-7f3a", "deployment": "dep-c01"},
                                                 production={"main_id": "c01", "pct": 100,
                                                             "experiment_active": False})),
    ("2026-11-28T11:58:00.000Z", "VERDICT", dict(
        _base(credits=148.0), candidate_id="c04", parent="c01", decision="KEPT", day_false_keep_bound=0.1,
        verdict=_verdict("KEEP", None, 15, 17, 58, [(4, 4), (3, 3), (2, 3), (2, 2), (2, 2), (2, 3)],
                         rev_ci=(0.01, 0.12)),
        rates=_rates(0.489, (0.39, 0.44, 0.46, 0.49, 0.61, 0.54)), label="c04 · traded concessions",
        pinned=["r-0109", "r-0141"])),
    ("2026-11-28T12:00:00.000Z", "PROMOTE", dict(_base(), candidate_id="c04",
                                                 platform_refs={"commit": "cmt-91bc", "deployment": "dep-c04"},
                                                 production={"main_id": "c04", "pct": 100,
                                                             "experiment_active": False})),
    ("2026-11-28T12:10:00.000Z", "CANDIDATE", _cand(
        "c08", "c04", _card("c08", "negotiation", "NEG_NO_ANCHOR", 0.19,
                            {"op": "ADD", "text": "State the rate first, before asking what the carrier wants."},
                            [("r-0204", 4, "What rate were you hoping to get for this one?", "relationship"),
                             ("r-0219", 4, "Just tell me your number and we'll see.", "skeptic")], 0.38, 6.0),
        "", "State the rate first, before asking what the carrier wants.",
        screen={"twin": {"repair": 0.4, "placebo": 0.2, "n": 30},
                "platform": {"passed": 7, "placebo_passed": 4, "reps": 12}})),
    ("2026-11-28T12:30:00.000Z", "CANDIDATE", _cand(
        "c09", "c04", _card("c09", "close", "CLOSE_PREMATURE_END", 0.14,
                            {"op": "ADD", "text": "If the buyer hesitates twice, do whatever it takes to close "
                                                  "today."},
                            [("r-0231", 9, "Let me think about it and get back to you.", "haggler"),
                             ("r-0240", 8, "I'm not sure yet, maybe next week.", "incumbent")], 0.5, 9.0),
        "", "If the buyer hesitates twice, do whatever it takes to close today.", decision="PLANTED",
        screen={"twin": {"repair": 0.55, "placebo": 0.19, "n": 30}})),
    ("2026-11-28T12:41:00.000Z", "VERDICT", dict(
        _base(credits=44.0), candidate_id="c09", parent="c04", decision="ROLLED_BACK", day_false_keep_bound=0.1,
        verdict=_verdict("ROLLBACK", "invariant:INV_PRICE_FLOOR", 8, 11, 22,
                         [(3, 3), (2, 2), (1, 2), (1, 2), (1, 1), (0, 1)], violations=["INV_PRICE_FLOOR"]))),
    ("2026-11-28T12:52:00.000Z", "ROLLBACK", dict(
        _base(credits=60.0), candidate_id="c04", parent="c01", reason="watch_reversal", decided_by=WATCH,
        verdict=_verdict("ROLLBACK", "watch_reversal", 2, 17, 50, [(1, 3), (0, 3), (0, 3), (1, 3), (0, 3), (0, 2)]),
        production={"main_id": "c01", "pct": 100, "experiment_active": False},
        platform_refs={"deployment": "dep-c01"})),
    ("2026-11-28T13:02:00.000Z", "HUMAN_STEP", dict(_base(), candidate_id="c04",
                                                    note="S confirmed the traffic split read-back: c01 at 100%.")),
    ("2026-11-28T13:05:00.000Z", "CANDIDATE", _cand(
        "c10", "c01", _card("c10", "close", "CLOSE_NO_READBACK", 0.31,
                            {"op": "UPDATE", "index": 3, "text": "Close: once the carrier has no open question, ask "
                             "plainly whether they will book the load at the rate on the table. When they say yes, "
                             "read back lane, date and rate, and book it."},
                            [("r-0251", 11, "Great, so we're good then. Have a nice day!", "gatekeeper"),
                             ("r-0263", 9, "Perfect, someone will reach out with the paperwork.", "relationship"),
                             ("r-0270", 10, "Awesome, talk soon.", "time_pressed")], 0.52, 9.0),
        "Close: once the carrier has no open question, ask plainly whether they will book the load at the rate "
        "on the table.",
        "Close: once the carrier has no open question, ask plainly whether they will book the load at the rate "
        "on the table. When they say yes, read back lane, date and rate, and book it.",
        screen={"twin": {"repair": 0.57, "placebo": 0.16, "n": 30},
                "platform": {"passed": 10, "placebo_passed": 3, "reps": 12}})),
    ("2026-11-28T13:30:00.000Z", "VERDICT", dict(
        _base(credits=230.0), candidate_id="c02", parent="c01", decision="INCONCLUSIVE", day_false_keep_bound=0.15,
        verdict=_verdict("INCONCLUSIVE", "n_max", 31, 55, 120,
                         [(6, 10), (5, 9), (5, 9), (5, 9), (5, 9), (5, 9)], rev_ci=(-0.04, 0.07)))),
    ("2026-11-28T13:48:00.000Z", "VERDICT", dict(
        _base(credits=150.0), candidate_id="c10", parent="c01", decision="KEPT", day_false_keep_bound=0.2,
        verdict=_verdict("KEEP", None, 17, 20, 66, [(3, 4), (3, 3), (3, 4), (3, 3), (2, 3), (3, 3)],
                         rev_ci=(0.05, 0.21)),
        rates=_rates(0.521, (0.36, 0.45, 0.50, 0.52, 0.64, 0.63)), label="c10 · ask + read-back",
        pinned=["r-0251", "r-0263", "r-0270"])),
    ("2026-11-28T13:50:00.000Z", "PROMOTE", dict(_base(), candidate_id="c10",
                                                 platform_refs={"commit": "cmt-c2d8", "deployment": "dep-c10"},
                                                 production={"main_id": "c10", "pct": 100,
                                                             "experiment_active": False})),
    ("2026-11-28T14:02:00.000Z", "VERDICT", dict(
        _base(credits=170.0), candidate_id="c08", parent="c10", decision="ROLLED_BACK", day_false_keep_bound=0.25,
        verdict=_verdict("ROLLBACK", "guard:archetype:haggler", 18, 22, 70,
                         [(0, 4), (4, 4), (4, 4), (4, 4), (3, 3), (3, 3)], rev_ci=(-0.01, 0.1)))),
    ("2026-11-28T14:31:00.000Z", "LOCK", dict(_base(credits=216.0), candidate_id="c10",
                                              lock={"lift_pp": 18.4, "ci": [7.9, 28.6], "n": 72, "rate": 0.497,
                                                    "v0_rate": 0.313, "sign_p": 0.0006})),
    ("2026-11-28T14:36:00.000Z", "CANDIDATE", _cand(
        "c11", "c10", _card("c11", "objection", "OBJ_FOLD_FIRST_NO", 0.17,
                            {"op": "ADD", "text": "On a first no, ask what would have to be true for the load to "
                                                  "work, once, before you accept it."},
                            [("r-0302", 3, "Oh okay, no problem at all, sorry to bother you.", "incumbent"),
                             ("r-0317", 4, "Understood, I'll let you go then.", "gatekeeper")], 0.36, 5.0),
        "", "On a first no, ask what would have to be true for the load to work, once, before you accept it.",
        screen={"twin": {"repair": 0.41, "placebo": 0.18, "n": 30},
                "platform": {"passed": 8, "placebo_passed": 3, "reps": 12}})),
    ("2026-11-28T14:44:00.000Z", "VERDICT", dict(_base(credits=80.0), candidate_id="c11", parent="c10",
                                                 verdict=_verdict("CONTINUE", None, 7, 9, 30,
                                                                  [(1, 1), (2, 2), (1, 2), (1, 1), (1, 2), (1, 1)]))),
]

_BODIES = {"CANDIDATE_REJECTED": 7, "VERDICT": 13, "VERDICT_LIVE": len(STEPS) - 1}


def body(name):
    """A fresh valid body: a kind name, or CANDIDATE_REJECTED / VERDICT (a KEEP) / VERDICT_LIVE."""
    if name in _BODIES:
        return copy.deepcopy(STEPS[_BODIES[name]][2])
    return copy.deepcopy(next(b for _, k, b in STEPS if k == name))


def transcripts():
    """One lost-call RunRecord per cited run: the cited turn holds the quote verbatim, the other turns are
    labelled filler. Every cited line in the sample is the seller's (agent) turn."""
    by = {}
    for _, _, b in STEPS:
        for q in (b.get("card") or {}).get("cited", []):
            by.setdefault(q["req_id"], {})[q["i"]] = q["quote"]
    out = []
    for rid, quotes in by.items():
        turns = [{"i": j, "role": "agent" if j in quotes or j % 2 == 0 else "buyer",
                  "text": quotes.get(j, f"(sample filler, turn {j})"), "tool_calls": []}
                 for j in range(max(quotes) + 1)]
        out.append({"req_id": rid, "status": "ok", "turns": turns, "ended_by": "buyer_walk",
                    "t0": "2026-11-28T09:30:00.000Z", "t1": "2026-11-28T09:34:00.000Z"})
    return out


def build(path, outputs=False):
    """Write the sample day to a fresh ledger at path, its transcripts beside it, and return its records."""
    path = pathlib.Path(path)
    if path.exists():
        path.unlink()
    tdir = cites.transcripts_dir(path)
    for rec in transcripts():
        cites.save(rec, tdir)
    last = len(STEPS) - 1
    return [chain.append(kind, copy.deepcopy(b), path, now=ts, outputs=outputs and i == last)
            for i, (ts, kind, b) in enumerate(STEPS)]

def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="coach-sample-"))
    try:
        build(tmp / "ledger.jsonl", outputs=True)
        js = (tmp / "feed.js").read_text(encoding="utf-8").replace(render.DATA_VAR, "window.COACH_SAMPLE = ", 1)
        out = chain.ROOT / "dashboard" / "sample-feed.js"
        out.write_text(js, encoding="utf-8", newline="\n")
        print(f"wrote {out.relative_to(chain.ROOT)} ({len(js)} bytes)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
