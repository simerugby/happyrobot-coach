"""Append-only, sha256-chained ledger (`runs/ledger.jsonl`).

Each line is exactly `canonical_json(record)`; `hash = canonical_hash(record without hash)` and
`prev_hash` is the previous line's hash (GENESIS for seq 0). Because the line must equal its
canonical form, a change to any byte of any line fails `verify`.

Every record validates against the frozen `LedgerRecord` shape plus its kind's fields
(`KIND_FIELDS`): the frozen shape has no slot for a pre-registration, A/A bands, measured rates,
a LOCK report, production state or the regression cases a KEEP pins, so those ride as kind-scoped
extension fields, and any field
that is neither frozen nor declared for the kind is refused.
"""
import copy
import datetime as _dt
import json
import math
import os
import pathlib
import sys
import threading

from coach import contracts as C

GENESIS = "0" * 64
RESERVED = ("seq", "ts", "prev_hash", "hash")
BASE_REQUIRED = ("engine", "tier", "decided_by", "cost")  # required frozen fields the caller supplies
FROZEN_FIELDS = tuple(k.rstrip("?") for k in C.SHAPES["LedgerRecord"][1])
ROOT = pathlib.Path(__file__).resolve().parents[2]
_LOCK = threading.Lock()


class LedgerError(Exception):
    """A refused append, a broken chain, or a ledger the feed cannot be built from."""


def default_path():
    env = os.environ.get("COACH_LEDGER")
    return pathlib.Path(env) if env else ROOT / "runs" / "ledger.jsonl"


# ------------------------------------------------------------------ field checkers (value -> [errors])
def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _t(pred, what):
    return lambda v: [] if pred(v) else [f"expected {what}, got {v!r:.60}"]


NUM = _t(_num, "a finite number")
INT = _t(lambda v: isinstance(v, int) and not isinstance(v, bool), "an integer")
STR = _t(lambda v: isinstance(v, str) and v != "", "a non-empty string")
BOOL = _t(lambda v: isinstance(v, bool), "a boolean")
FROZEN = None  # a frozen LedgerRecord field: the base shape checks its type


def _enum(values):
    return _t(lambda v: v in values, f"one of {list(values)}")


def _ref(kind):
    return lambda v: C.errors(kind, v)


def _obj(fields):
    def check(v):
        if not isinstance(v, dict):
            return [f"expected an object, got {v!r:.60}"]
        errs, names = [], set()
        for raw, chk in fields.items():
            name = raw.rstrip("?")
            names.add(name)
            if name not in v:
                if not raw.endswith("?"):
                    errs.append(f"{name}: missing")
            else:
                errs += [f"{name}: {e}" for e in chk(v[name])]
        errs += [f"{k}: unknown field" for k in v if k not in names]
        return errs
    return check


def _map(chk):
    return lambda v: ([f"expected an object, got {v!r:.60}"] if not isinstance(v, dict) else
                      [f"{k}: {e}" for k, x in v.items() for e in chk(x)])


def _pair(v):
    return [] if isinstance(v, list) and len(v) == 2 and all(_num(x) for x in v) else [f"expected [lo, hi], got {v!r:.60}"]


RATE = _t(lambda v: _num(v) and 0 <= v <= 1, "a rate in [0, 1]")
RATES = _obj({"select": RATE, "per_arch": _map(RATE)})
BAND = _obj({"lo": NUM, "hi": NUM})
PRODUCTION = _obj({"main_id": STR, "pct": NUM, "experiment_active": BOOL})
LOCK_REPORT = _obj({"lift_pp": NUM, "ci": _pair, "n": INT, "rate?": RATE, "v0_rate?": RATE,
                    "rel?": NUM, "sign_p?": NUM})
LINT = _t(lambda v: isinstance(v, list) and all(
    isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("severity"), str) for x in v),
    "a list of {id, severity, msg}")
REASON = _t(C.is_reason, f"a reason from the closed set {list(C.REASON_FORMS)}")
PINNED = _t(lambda v: isinstance(v, list) and v and all(isinstance(x, str) and x for x in v),
            "a non-empty list of regression case ids")

# Kind-specific fields. A trailing "?" marks an optional field; FROZEN reuses the frozen shape's check.
KIND_FIELDS = {
    "PREREG": {"prereg": _ref("Prereg"), "production": PRODUCTION},
    "AA": {"candidate_id": STR, "aa": _ref("AABands"), "band": BAND, "rates": RATES},
    "CANDIDATE": {"candidate_id": STR, "parent": STR, "card": FROZEN, "diff": FROZEN, "lint": LINT,
                  "proposer": STR, "screen?": FROZEN,
                  "decision?": _enum(("REJECTED_LINT", "PROPOSED_ONLY", "NO_FINALIST", "PLANTED"))},
    "VERDICT": {"candidate_id": STR, "verdict": FROZEN, "parent?": FROZEN,
                "decision?": _enum(("KEPT", "ROLLED_BACK", "INCONCLUSIVE")), "day_false_keep_bound?": NUM,
                "rates?": RATES, "n_max?": INT, "label?": STR, "pinned?": PINNED},
    "PROMOTE": {"candidate_id": STR, "platform_refs": FROZEN, "production": PRODUCTION},
    "ROLLBACK": {"candidate_id": STR, "parent": STR, "reason": REASON, "verdict?": FROZEN,
                 "production?": PRODUCTION, "platform_refs?": FROZEN},
    "LOCK": {"candidate_id": STR, "lock": LOCK_REPORT, "verdict?": FROZEN},
    "FREEZE": {"production": PRODUCTION, "candidate_id?": STR, "platform_refs?": FROZEN},
    "METRIC_CHANGE": {"metric": _enum(C.METRICS), "reason": REASON, "note": STR},
    "HUMAN_STEP": {"note": STR, "candidate_id?": STR},
    "ENV_EVENT": {"note": STR, "event": STR},
}
_GATE_TO_LEDGER = {"KEEP": "KEPT", "ROLLBACK": "ROLLED_BACK", "INCONCLUSIVE": "INCONCLUSIVE"}
# Frozen optional fields any kind may carry: they describe provenance, never state.
_ANY_KIND = ("seq", "ts", "prev_hash", "hash", "kind", "engine", "tier", "decided_by", "cost", "proposer",
             "platform_refs")


def _cross(rec):
    k, errs = rec.get("kind"), []
    if k == "CANDIDATE" and rec.get("decision") == "REJECTED_LINT":
        if not any(x.get("severity") == "block" for x in rec.get("lint") or []):
            errs.append("REJECTED_LINT needs a lint item with severity 'block'")
    if k == "VERDICT" and isinstance(rec.get("verdict"), dict):
        gate = rec["verdict"].get("decision")
        if gate == "CONTINUE":
            if "decision" in rec:
                errs.append("an interim (CONTINUE) verdict carries no decision")
        else:
            if rec.get("decision") != _GATE_TO_LEDGER.get(gate):
                errs.append(f"gate said {gate}: decision must be {_GATE_TO_LEDGER.get(gate)}, got {rec.get('decision')}")
            if "day_false_keep_bound" not in rec:
                errs.append("a final verdict prints its day_false_keep_bound")
            if rec.get("decision") == "KEPT" and "rates" not in rec:
                errs.append("a KEPT verdict carries the candidate's SELECT rates")
        if "pinned" in rec and rec.get("decision") != "KEPT":
            errs.append("only a KEPT verdict pins regression cases (its fixed losses)")
    if k == "METRIC_CHANGE" and rec.get("reason") != "metric_change":
        errs.append("METRIC_CHANGE reason must be 'metric_change'")
    return errs


def _finite(x, path="$"):
    if isinstance(x, float) and not math.isfinite(x):
        return [f"{path}: non-finite number"]
    if isinstance(x, dict):
        return [e for k, v in x.items() for e in _finite(v, f"{path}.{k}")]
    if isinstance(x, list):
        return [e for i, v in enumerate(x) for e in _finite(v, f"{path}[{i}]")]
    return []


def record_errors(rec):
    """Every reason `rec` is not a valid ledger line of its kind (chain links not included)."""
    if not isinstance(rec, dict):
        return ["record is not an object"]
    errs = C.errors("LedgerRecord", rec, strict=False) + _finite(rec)
    kind = rec.get("kind")
    if kind not in KIND_FIELDS:
        return errs or [f"unknown kind {kind!r}"]
    spec = KIND_FIELDS[kind]
    allowed = set(_ANY_KIND) | {n.rstrip("?") for n in spec}
    # a round with no finalist (L7) has no card to show: card and diff stay optional, as in the frozen shape
    cardless = {"card", "diff"} if kind == "CANDIDATE" and rec.get("decision") == "NO_FINALIST" else set()
    for raw, chk in spec.items():
        name = raw.rstrip("?")
        if name not in rec:
            if not raw.endswith("?") and name not in cardless:
                errs.append(f"{kind}.{name}: missing")
        elif chk is not None:
            errs += [f"{kind}.{name}: {e}" for e in chk(rec[name])]
    errs += [f"{kind}.{f}: not a field of {kind}" for f in rec if f not in allowed]
    return errs + _cross(rec)


# ------------------------------------------------------------------ reading and verifying
def _hash(rec):
    return C.canonical_hash({k: v for k, v in rec.items() if k != "hash"})


_CHECKED = {}  # canonical line text -> its record_errors (pure, so safe to reuse across scans)


def _line_errors(text, rec):
    if text not in _CHECKED:
        if len(_CHECKED) > 4096:
            _CHECKED.clear()
        _CHECKED[text] = record_errors(rec)
    return _CHECKED[text]


def _scan(path, first=False):
    """(records, errors) for the ledger at path; errors empty means the chain verifies.
    first=True stops at the first bad line (verify only needs a yes or no)."""
    path = pathlib.Path(path)
    if not path.is_file():
        return [], [f"{path.name}: no such ledger"]
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        return [], ["torn tail: the last line has no newline (run repair)"]
    recs, errs, prev = [], [], GENESIS
    for i, line in enumerate(raw.split(b"\n")[:-1] if raw else []):
        try:
            text = line.decode("utf-8")
            rec = json.loads(text)
        except (UnicodeDecodeError, ValueError) as e:
            errs.append(f"line {i}: not JSON ({e.__class__.__name__})")
            break
        if not isinstance(rec, dict):
            errs.append(f"line {i}: not an object")
            break
        if text != C.canonical_json(rec):
            errs.append(f"line {i}: not in canonical form (edited by hand?)")
        errs += [f"line {i}: {e}" for e in _line_errors(text, rec)]
        if rec.get("seq") != i:
            errs.append(f"line {i}: seq {rec.get('seq')!r}, expected {i}")
        if rec.get("prev_hash") != prev:
            errs.append(f"line {i}: prev_hash does not link to line {i - 1}")
        if rec.get("hash") != _hash(rec):
            errs.append(f"line {i}: hash does not match its content")
        prev = rec.get("hash")
        recs.append(rec)
        if first and errs:
            break
    return recs, errs


def verify_report(path=None):
    return _scan(path or default_path())[1]


def verify(path=None):
    """True when every line is canonical, valid for its kind, and linked by sha256 to the previous one."""
    return not _scan(path or default_path(), first=True)[1]


def read(path=None):
    """The records of a verified ledger; raises LedgerError on any chain error."""
    recs, errs = _scan(path or default_path())
    if errs:
        raise LedgerError("ledger does not verify: " + "; ".join(errs[:5]))
    return recs


def repair(path=None):
    """Drop a torn final line (a crash mid-write) and return the bytes removed. Touches nothing else."""
    path = pathlib.Path(path or default_path())
    raw = path.read_bytes()
    if not raw or raw.endswith(b"\n"):
        return 0
    keep = raw.rfind(b"\n") + 1
    with open(path, "r+b") as f:
        f.truncate(keep)
    return len(raw) - keep


# ------------------------------------------------------------------ appending
def utc_ts(now=None):
    if isinstance(now, str):
        return now
    t = (now or _dt.datetime.now(_dt.timezone.utc)).astimezone(_dt.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def append(kind, body, path=None, *, now=None, outputs=True):
    """Add one record (seq, ts, prev_hash, hash added here) and return it.

    Refuses, writing nothing, when the body is invalid for its kind or the existing chain does not
    verify. With outputs=True it then rewrites feed.json, feed.js and CHANGELOG.md beside the ledger;
    a failure there is reported on stderr and never raised, since the line is already written.
    """
    path = pathlib.Path(path or default_path())
    if not isinstance(body, dict):
        raise LedgerError("body must be an object")
    clash = [k for k in RESERVED + ("kind",) if k in body and not (k == "kind" and body[k] == kind)]
    if clash:
        raise LedgerError(f"the ledger sets {clash} itself")
    with _LOCK:
        recs, errs = ([], []) if not path.exists() else _scan(path)
        if errs:
            raise LedgerError("refusing to append to a ledger that does not verify: " + "; ".join(errs[:3]))
        rec = copy.deepcopy(body)
        rec.update(kind=kind, seq=len(recs), ts=utc_ts(now), prev_hash=recs[-1]["hash"] if recs else GENESIS)
        try:
            rec = json.loads(C.canonical_json(rec))  # what read() will return: tuples become lists
        except (TypeError, ValueError) as e:
            raise LedgerError(f"body is not JSON: {e}") from e
        rec["hash"] = _hash(rec)
        errs = record_errors(rec)
        if errs:
            raise LedgerError(f"{kind} refused: " + "; ".join(errs[:8]))
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as f:
            f.write(C.canonical_json(rec).encode("utf-8") + b"\n")
            f.flush()
            os.fsync(f.fileno())
        if outputs:  # derived files: a failure here must not read as "not appended" (a retry would duplicate)
            from coach.ledger import render
            try:
                render.write_outputs(path)
            except Exception as e:  # noqa: BLE001 - the line is durable; the next append rewrites the outputs
                sys.stderr.write(f"ledger: seq {rec['seq']} appended, outputs not rewritten: {e!r}\n")
    return copy.deepcopy(rec)
