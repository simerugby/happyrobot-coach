"""Codex (L6, D9): the sales codex as the proposer reads it.

codex.json is a byte copy of research/sales/codex.json (SOURCE_SHA256; tests/brain/test_codex.py re-checks it).

digest()        [{id, when, line_template}]: the DELTA-SPEC D9 tie order, then the codex rank; a behaviour the
                twin measured to hurt (B05, ARM02) is left out
practitioner()  [{id, when, line_template}]: the NEW practitioner rows. SUPPORTED rows confirm a behaviour the
                digest already carries; REFUSED and CONTRADICTED rows are lint material, never proposals
new_codes()     the codex's failure codes, in the taxonomy's fields (merged by system.taxonomy)
bundles()       [{step, behaviours}]: the structural steps of the first rounds, BUNDLE_SIZE digest behaviours
                each, grouped by the stage of their first failure code
phase(round)    "structural" for rounds 1..STRUCTURAL_ROUNDS, else "tactic" (round unknown: "tactic")
block(phase, allow_restructure)   what the packer sends inside <codex>
cause_errors(cause)               [] when cause starts codex:<known id> or codex:none
"""
import functools
import json
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
PATH = HERE / "codex.json"
SOURCE = "research/sales/codex.json"
SOURCE_SHA256 = "0a6ae7bb653f8bdda31049df9bbdad974adc1aaf668c76fb57a8412bc2d00187"

TIE_ORDER = ("B01", "B02", "B03", "B04", "B07", "B08", "B11")  # DELTA-SPEC D9: no measured effect beat noise
STRUCTURAL_ROUNDS = 2   # READINESS risk 4: one 90-min box fits about 2 decisions; the first box goes bundled
BUNDLE_SIZE = 3         # STRATEGY §4 Bundles: the top 3
STEPS = (("close", "CLOSE_"), ("objection", "OBJ_"))   # the structural steps D9 names besides RESTRUCTURE
CAUSE_RE = re.compile(r"^codex:(B\d{2}|P\d{2}|none)\b")


@functools.lru_cache(maxsize=1)
def load():
    return json.loads(PATH.read_text(encoding="utf-8"))


def hurts():
    return [b["id"] for b in load()["behaviours"] if (b.get("measured") or {}).get("verdict") == "hurts"]


def _ordered():
    bad = set(hurts())
    rows = [b for b in load()["behaviours"] if b["id"] not in bad]
    tie = {k: i for i, k in enumerate(TIE_ORDER)}
    rank = {b["id"]: i for i, b in enumerate(rows)}
    return sorted(rows, key=lambda b: (tie.get(b["id"], len(tie)), rank[b["id"]]))


def digest():
    return [{"id": b["id"], "when": b["when"], "line_template": b["line_template"]} for b in _ordered()]


def practitioner():
    return [{"id": p["id"], "when": p["when"], "line_template": p["line_template"]}
            for p in load()["practitioner"] if p["status"] == "NEW"]


def new_codes():
    keys = ("code", "stage", "definition", "signal", "typical_turn", "fault_test", "source")
    return [{k: c[k] for k in keys if k in c} for c in load()["new_failure_codes"]]


def bundles():
    out = []
    for step, prefix in STEPS:
        ids = [b["id"] for b in _ordered() if b["failure_codes"] and b["failure_codes"][0].startswith(prefix)]
        out.append({"step": step, "behaviours": ids[:BUNDLE_SIZE]})
    return out


def turn_plan():
    return [{"turn": t["turn"], "must_happen": t["must_happen"], "behaviours": t["behaviours"]}
            for t in load()["turn_plan"]]


def measured():
    m = load()["measurement"]
    pc = m["positive_control"]
    return {"resolution": m["resolution"], "hurts": hurts(),
            "bundled_rewrite": f"{pc['effect']:+.2f} {pc['ci95']} {pc['verdict']}",
            "single_tactics": "every single behaviour tested sat within noise"}


def phase(round_no):
    return "structural" if isinstance(round_no, int) and 1 <= round_no <= STRUCTURAL_ROUNDS else "tactic"


def block(ph, allow_restructure=False):
    out = {"phase": ph, "measured": measured(), "behaviours": digest()}
    if ph == "structural":
        out["bundles"] = bundles()
        if allow_restructure:
            out["turn_plan"] = turn_plan()
    else:
        out["practitioner"] = practitioner()
    return out


def known_ids():
    return {b["id"] for b in digest()} | {p["id"] for p in practitioner()}


def cause_errors(cause):
    m = CAUSE_RE.match(cause or "")
    if not m:
        return ["cause must start codex:<id> (the one codex behaviour the edit installs) or codex:none"]
    cid = m.group(1)
    if cid in hurts():
        return [f"cause cites {cid}, which the twin measured to hurt; propose another behaviour"]
    if cid != "none" and cid not in known_ids():
        return [f"cause cites {cid}, which is not in the codex block sent"]
    return []


def cause_id(cause):
    m = CAUSE_RE.match(cause or "")
    return m.group(1) if m else None
