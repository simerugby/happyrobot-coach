"""Frozen record shapes from CONTRACT.md, their validators, the closed reason set and the shared errors (L0).

    validate(kind, obj)        -> obj, or raises ContractError listing every problem
    errors(kind, obj)          -> list[str], empty when valid
    is_reason(r)               -> bool, the closed Verdict reason set
    example(kind)              -> a fresh valid instance, for fixtures
    canonical_hash(obj)        -> sha256 hex of canonical JSON

Records are JSON dicts. Unknown keys are errors (strict=True, the frozen default). Free-form maps
(counters, outputs, usage, ...) accept any keys. Ids are strings, times are UTC ISO strings,
money and rates are numbers (int or float, never bool).
"""
import copy
import datetime as _dt
import hashlib
import json
import re

# ------------------------------------------------------------------ errors
class ContractError(ValueError):
    """A record does not match its frozen shape. .errors lists every problem."""
    def __init__(self, kind, errs):
        self.kind, self.errors = kind, list(errs)
        super().__init__(f"{kind}: " + "; ".join(self.errors))


class SchemaError(Exception):
    """A model reply failed its schema twice (llm.complete retries once). .errors, .text hold the last miss."""
    def __init__(self, msg, errors=(), text=""):
        self.errors, self.text = list(errors), text
        super().__init__(msg)


class HRError(Exception):
    """Base of the adapter errors in the frozen HRAdapter interface (shared by coach.hr and coach.stubs)."""


class Conflict(HRError):
    """409 on a counter-guarded write that survived one refresh."""


class RateLimited(HRError):
    def __init__(self, retry_after=1.0, msg="rate limited"):
        self.retry_after = float(retry_after)
        super().__init__(f"{msg} (retry_after={self.retry_after})")


class Transient(HRError):
    """5xx, timeout or connection error: retry later, never counted as a run result."""


class Refused(HRError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


class Mismatch(HRError):
    """A read-back after a write does not hash to what was written."""


# ------------------------------------------------------------------ canonical hashing
def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_hash(obj):
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ closed sets
SPLITS = ("TRAIN", "SELECT", "LOCK", "OOD", "GOLDEN", "BLIND")
EXPECT = ("close", "walk", "adversarial")
EDIT_OPS = ("ADD", "UPDATE", "REMOVE", "RESTRUCTURE")
ARMS = ("champion", "candidate", "previous", "v0")
ENGINES = ("twin", "platform")
ROLES = ("agent", "buyer")
RUN_STATUS = ("ok", "env_error")
ENDED_BY = ("buyer_accept", "buyer_walk", "cap", "agent_end", "timeout", "error")
TRIAGE = ("agent", "simulator", "unwinnable")
LOSS = ("process", "price")
METRICS = ("close", "revenue")
DECISIONS = ("CONTINUE", "KEEP", "ROLLBACK", "INCONCLUSIVE")
LEDGER_KINDS = ("PREREG", "AA", "CANDIDATE", "VERDICT", "PROMOTE", "ROLLBACK", "LOCK", "FREEZE",
                "METRIC_CHANGE", "HUMAN_STEP", "ENV_EVENT")
TIERS = ("A", "B", "C")
LEDGER_DECISIONS = ("KEPT", "ROLLED_BACK", "INCONCLUSIVE", "REJECTED_LINT", "NO_FINALIST",
                    "PROPOSED_ONLY", "PLANTED")
L_KEEP = 20

REASON_FORMS = ("invariant:<id>", "harm", "n_max", "guard:archetype:<s>", "guard:revenue",
                "guard:regression", "guard:run_fail", "lint:<id>", "no_finalist", "watch_reversal",
                "metric_change")
_REASON_RE = re.compile(
    r"^(?:invariant:[A-Za-z0-9_]+|harm|n_max|guard:archetype:\S+|guard:revenue|guard:regression"
    r"|guard:run_fail|lint:[A-Za-z0-9_]+|no_finalist|watch_reversal|metric_change)$")


def is_reason(r):
    return isinstance(r, str) and bool(_REASON_RE.match(r))


# ------------------------------------------------------------------ spec mini-language
# A spec is: "str" | "int" | "num" | "bool" | "any" | "dict" | "list" | "iso"
#   | ("enum", values) | ("list", spec) | ("map", spec) | ("obj", {field: spec}) | ("ref", kind)
#   | ("null", spec) | ("or", spec, ...) | callable(value, path, errs, strict)
# A field name ending in "?" is optional.
def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_iso_utc(v):
    if not isinstance(v, str):
        return False
    try:
        t = _dt.datetime.fromisoformat(v)
    except ValueError:
        return False
    return t.tzinfo is not None and t.utcoffset() == _dt.timedelta(0)


_SIMPLE = {
    "str": (lambda v: isinstance(v, str), "a string"),
    "int": (_is_int, "an integer"),
    "num": (_is_num, "a number"),
    "bool": (lambda v: isinstance(v, bool), "a boolean"),
    "dict": (lambda v: isinstance(v, dict), "an object"),
    "list": (lambda v: isinstance(v, list), "a list"),
    "iso": (_is_iso_utc, "a UTC ISO time string"),
    "any": (lambda v: True, "anything"),
}


def _check(spec, v, path, errs, strict):
    if callable(spec):
        spec(v, path, errs, strict)
        return
    if isinstance(spec, str):
        ok, what = _SIMPLE[spec]
        if not ok(v):
            errs.append(f"{path}: expected {what}, got {_show(v)}")
        return
    tag = spec[0]
    if tag == "enum":
        if not (isinstance(v, (str, int)) and not isinstance(v, bool) and v in spec[1]):
            errs.append(f"{path}: expected one of {list(spec[1])}, got {_show(v)}")
    elif tag == "null":
        if v is not None:
            _check(spec[1], v, path, errs, strict)
    elif tag == "or":
        trials = []
        for s in spec[1:]:
            e = []
            _check(s, v, path, e, strict)
            if not e:
                return
            trials.append(e)
        errs.append(f"{path}: matches no alternative ({'; '.join(t[0] for t in trials)})")
    elif tag == "list":
        if not isinstance(v, list):
            errs.append(f"{path}: expected a list, got {_show(v)}")
            return
        for i, x in enumerate(v):
            _check(spec[1], x, f"{path}[{i}]", errs, strict)
    elif tag == "map":
        if not isinstance(v, dict):
            errs.append(f"{path}: expected an object, got {_show(v)}")
            return
        for k, x in v.items():
            if not isinstance(k, str):
                errs.append(f"{path}: key {k!r} is not a string")
            _check(spec[1], x, f"{path}.{k}", errs, strict)
    elif tag == "obj":
        _check_obj(spec[1], v, path, errs, strict)
    elif tag == "ref":
        _check_kind(spec[1], v, path, errs, strict)
    else:  # pragma: no cover - a bad spec is an L0 bug
        raise AssertionError(f"bad spec {spec!r}")


def _check_obj(fields, v, path, errs, strict):
    if not isinstance(v, dict):
        errs.append(f"{path}: expected an object, got {_show(v)}")
        return
    names = set()
    for raw, spec in fields.items():
        opt = raw.endswith("?")
        name = raw[:-1] if opt else raw
        names.add(name)
        if name not in v:
            if not opt:
                errs.append(f"{path}.{name}: missing")
            continue
        _check(spec, v[name], f"{path}.{name}", errs, strict)
    if strict:
        for k in v:
            if k not in names:
                errs.append(f"{path}.{k}: unknown field")


def _show(v):
    s = repr(v)
    return s if len(s) <= 60 else s[:57] + "..."


# ------------------------------------------------------------------ Plate paragraphs
def _paragraph(v, path, errs, strict):
    """Plate Paragraph: {type: "paragraph", children: [leaf | variable]} (fake_hr CHOICE 16)."""
    if not isinstance(v, dict) or v.get("type") != "paragraph" or not isinstance(v.get("children"), list):
        errs.append(f"{path}: expected {{type: 'paragraph', children: [...]}}, got {_show(v)}")
        return
    for i, c in enumerate(v["children"]):
        p = f"{path}.children[{i}]"
        if not isinstance(c, dict):
            errs.append(f"{p}: expected an object")
        elif c.get("type") == "variable":
            for k in ("group_id", "variable_id"):
                if not isinstance(c.get(k), str) or not c.get(k):
                    errs.append(f"{p}.{k}: a variable chip needs a non-empty string")
        elif "text" in c:
            if not isinstance(c["text"], str):
                errs.append(f"{p}.text: expected a string")
        else:
            errs.append(f"{p}: neither a text leaf nor a variable chip")


def text_leaves(paragraphs):
    """Every text leaf string in a Paragraph[] (variable chips excluded)."""
    out = []
    for p in paragraphs or []:
        for c in (p.get("children") or []) if isinstance(p, dict) else []:
            if isinstance(c, dict) and c.get("type") != "variable" and isinstance(c.get("text"), str):
                out.append(c["text"])
    return out


PARAGRAPHS = ("list", _paragraph)
ID = "str"
_STR_OR_OBJ = ("or", "str", "dict")

# ------------------------------------------------------------------ frozen shapes
SHAPES = {
    "Paragraph": _paragraph,
    "World": ("obj", {
        "world_id": ID, "split": ("enum", SPLITS), "archetype": "str", "domain": "str",
        "persona": _STR_OR_OBJ,
        "hidden": ("obj", {"reservation": "num", "walk_turn": ("null", "int"), "objections": ("list", "str")}),
        "opening": "str", "expect": ("enum", EXPECT), "hash": "str"}),
    "Snapshot": ("obj", {
        "slot": ID, "paragraphs": PARAGRAPHS, "prompt_md": "str", "initial_message": ("null", "str"),
        "model": _STR_OR_OBJ, "counters": ("map", "int"), "prompt_hash": "str"}),
    "EditOp": ("obj", {"op": ("enum", EDIT_OPS), "index?": "int", "text?": "str", "paragraphs?": PARAGRAPHS}),
    "Arm": ("obj", {"arm": ("enum", ARMS), "slot": ID, "prompt_hash": "str"}),
    "RunRequest": ("obj", {
        "req_id": ID, "pair_id": ID, "arm": ("ref", "Arm"), "world": ("ref", "World"), "cap": "int",
        "adversary_model": "str", "replicate": "int", "engine": ("enum", ENGINES)}),
    "Turn": ("obj", {"i": "int", "role": ("enum", ROLES), "text": "str", "tool_calls": ("list", "dict"),
                     "message_id?": ("null", ID)}),
    "RunRecord": ("obj", {
        "req_id": ID, "status": ("enum", RUN_STATUS), "turns": ("list", ("ref", "Turn")),
        "ended_by": ("enum", ENDED_BY),
        "platform?": ("obj", {"handle": ID, "target_run_id": ("null", ID), "result_state": ("null", "str"),
                              "audit_remarks": ("list", "dict"), "outputs": "dict", "credits?": ("null", "num")}),
        "t0": "iso", "t1": "iso", "usage?": ("map", "num")}),
    "Outcome": ("obj", {
        "req_id": ID, "sold": lambda v, p, e, s: None if (v is None or (_is_int(v) and v in (0, 1)))
        else e.append(f"{p}: expected 0, 1 or null, got {_show(v)}"),
        "price?": ("null", "num"), "revenue": "num", "floor_ok": "bool", "rounds": "int",
        "violations": ("list", "str"), "ambiguous": "bool",
        "evidence": ("list", ("obj", {"i": "int", "quote": "str"}))}),
    "Pair": ("obj", {"pair_id": ID, "world_id": ID, "archetype": "str", "replicate": "int",
                     "champion": ("ref", "Outcome"), "candidate": ("ref", "Outcome")}),
    "Tag": ("obj", {"req_id": ID, "triage": ("enum", TRIAGE), "loss": ("enum", LOSS), "stage": "str",
                    "pivot_i": ("null", "int"), "code": "str", "note": "str", "quote": "str"}),
    "Card": ("obj", {
        "card_id": ID, "mode": "str", "share": "num", "cause": "str", "op": ("ref", "EditOp"),
        "cited": ("list", ("obj", {"req_id": ID, "i": "int", "quote": "str", "archetype": "str"})),
        "predict": ("obj", {"repair": "num", "lift_pp": "num"}), "bundle_of?": ("list", ID),
        "losses?": ("obj", {"k": "int", "n": "int"})}),
    "Prereg": ("obj", {
        "metric": ("enum", METRICS), "guard": ("or", "str", "dict", "list"), "L_keep": "num", "n_max": "int",
        "K": "int", "caps": ("list", "int"), "adversary_models": ("list", "str"), "splits_hash": "str",
        "northstars": ("list", _STR_OR_OBJ), "invariants_hash": "str", "policy_hash": "str"}),
    "AABands": ("obj", {"q95_net": ("map", "num"), "rev_half_band": "num", "F95": "num", "rho": "num",
                        "disc_rate": "num", "pairs": "int"}),
    "Verdict": ("obj", {
        "decision": ("enum", DECISIONS), "reason": ("null", "str"), "k": "int", "m": "int", "L": "num",
        "L_harm": "num", "per_arch": ("map", ("obj", {"k": "int", "m": "int", "net": "num", "bound": "num"})),
        "rev_ci": ("list", ("null", "num")), "reg_flips": "int", "violations": ("or", "int", ("list", "str")),
        "run_fail_L": "num", "pairs": "int"}),
    "LedgerRecord": ("obj", {
        "seq": "int", "ts": "iso", "prev_hash": "str", "hash": "str", "kind": ("enum", LEDGER_KINDS),
        "candidate_id?": ("null", ID), "parent?": ("null", ID), "engine": ("enum", ENGINES),
        "tier": ("enum", TIERS), "card?": ("ref", "Card"),
        "diff?": ("obj", {"before": ("or", "str", "list"), "after": ("or", "str", "list"), "words_delta": "int"}),
        "lint?": ("list", "dict"),
        "screen?": ("obj", {"twin?": ("obj", {"repair": "num", "placebo": "num", "n": "int"}),
                            "platform?": ("obj", {"passed": "num", "placebo_passed": "num", "reps": "int"})}),
        "verdict?": ("ref", "Verdict"), "decision?": ("enum", LEDGER_DECISIONS), "decided_by": "str",
        "proposer?": "str", "platform_refs?": ("obj", {"commit?": ("null", "str"), "deployment?": ("null", "str"),
                                                       "version?": ("null", "str")}),
        "cost": ("obj", {"claude_usd": "num", "hr_credits": "num"}), "day_false_keep_bound?": ("null", "num")}),
    "Feed": ("obj", {
        "meta": ("obj", {"metric": ("enum", METRICS), "prereg_hash": "str", "tier": ("enum", TIERS),
                         "engine": ("enum", ENGINES), "updated": "iso"}),
        "aa_band": ("obj", {"lo": "num", "hi": "num"}),
        "staircase": ("list", ("obj", {"step": "int", "champion_id": ID, "label": "str", "select_rate": "num",
                                       "lock_rate": ("null", "num"), "ts": "iso"})),
        "candidates": ("list", ("obj", {"id": ID, "mode": "str", "decision": ("null", ("enum", LEDGER_DECISIONS)),
                                        "reason": ("null", "str"), "k": "int", "m": "int", "L": "num",
                                        "ledger_seq": "int"})),
        "archetype_grid": ("list", ("obj", {"archetype": "str", "champion": "num", "v0": "num"})),
        "funnel": ("obj", {"proposed": "int", "lint_pass": "int", "screened": "int", "gated": "int", "kept": "int"}),
        "production": ("obj", {"main_id": ID, "pct": "num", "experiment_active": "bool"}),
        "live": ("null", ("obj", {"candidate_id": ID, "k": "int", "m": "int", "L": "num", "pairs": "int",
                                  "n_max": "int"})),
        "lock": ("null", ("obj", {"lift_pp": "num", "ci": ("list", "num"), "n": "int"}))}),
}
KINDS = tuple(SHAPES)


# ------------------------------------------------------------------ cross-field rules
def _x_editop(v, path, errs):
    op, has_text, has_par = v.get("op"), "text" in v, "paragraphs" in v
    if isinstance(v.get("text"), str) and "{{" in v["text"]:
        errs.append(f"{path}.text: contains '{{{{' (variables are chips, never typed text)")
    if any("{{" in t for t in text_leaves(v.get("paragraphs") if isinstance(v.get("paragraphs"), list) else [])):
        errs.append(f"{path}.paragraphs: a text leaf contains '{{{{'")
    if "index" in v and _is_int(v["index"]) and v["index"] < 0:
        errs.append(f"{path}.index: must be >= 0")
    if op in ("UPDATE", "REMOVE") and "index" not in v:
        errs.append(f"{path}.index: {op} needs an index")
    if op in ("ADD", "UPDATE") and not (has_text or has_par):
        errs.append(f"{path}: {op} needs text or paragraphs")
    if op == "REMOVE" and (has_text or has_par):
        errs.append(f"{path}: REMOVE carries no text or paragraphs")
    if op == "RESTRUCTURE" and not (isinstance(v.get("paragraphs"), list) and v["paragraphs"]):
        errs.append(f"{path}.paragraphs: RESTRUCTURE needs the full non-empty Paragraph[]")


def _x_verdict(v, path, errs):
    r, d = v.get("reason"), v.get("decision")
    if r is None:
        if d in ("ROLLBACK", "INCONCLUSIVE"):
            errs.append(f"{path}.reason: {d} needs a reason from the closed set")
    elif isinstance(r, str) and not is_reason(r):
        errs.append(f"{path}.reason: {r!r} is not in the closed set {list(REASON_FORMS)}")
    ci = v.get("rev_ci")
    if isinstance(ci, list) and len(ci) != 2:
        errs.append(f"{path}.rev_ci: expected [lo, hi]")
    for f in ("k", "m", "pairs", "reg_flips"):
        if _is_int(v.get(f)) and v[f] < 0:
            errs.append(f"{path}.{f}: must be >= 0")
    if _is_int(v.get("k")) and _is_int(v.get("m")) and v["k"] > v["m"]:
        errs.append(f"{path}: k > m")


def _x_prereg(v, path, errs):
    if _is_num(v.get("L_keep")) and v["L_keep"] != L_KEEP:
        errs.append(f"{path}.L_keep: frozen at {L_KEEP}, got {v['L_keep']}")
    for f in ("n_max", "K"):
        if _is_int(v.get(f)) and v[f] < 1:
            errs.append(f"{path}.{f}: must be >= 1")


def _x_ledger(v, path, errs):
    if isinstance(v.get("decided_by"), str) and not re.match(r"^gate@\S+$", v["decided_by"]):
        errs.append(f"{path}.decided_by: expected 'gate@<git sha>'")
    if _is_int(v.get("seq")) and v["seq"] < 0:
        errs.append(f"{path}.seq: must be >= 0")


def _x_feed(v, path, errs):
    for i, c in enumerate(v.get("candidates") or []):
        if isinstance(c, dict) and isinstance(c.get("reason"), str) and not is_reason(c["reason"]):
            errs.append(f"{path}.candidates[{i}].reason: {c['reason']!r} is not in the closed set")


def _x_runrecord(v, path, errs):
    turns = v.get("turns")
    if isinstance(turns, list):
        idx = [t.get("i") for t in turns if isinstance(t, dict)]
        if idx != list(range(len(idx))):
            errs.append(f"{path}.turns: i must run 0..n-1 in order, got {idx[:12]}")
    if _is_iso_utc(v.get("t0")) and _is_iso_utc(v.get("t1")):
        if _dt.datetime.fromisoformat(v["t1"]) < _dt.datetime.fromisoformat(v["t0"]):
            errs.append(f"{path}: t1 before t0")


def _x_card(v, path, errs):
    if _is_num(v.get("share")) and not 0 <= v["share"] <= 1:
        errs.append(f"{path}.share: must be in [0, 1]")
    lo = v.get("losses")
    if isinstance(lo, dict) and _is_int(lo.get("k")) and _is_int(lo.get("n")) and not 0 <= lo["k"] <= lo["n"]:
        errs.append(f"{path}.losses: need 0 <= k <= n")


CROSS = {"EditOp": _x_editop, "Verdict": _x_verdict, "Prereg": _x_prereg, "LedgerRecord": _x_ledger,
         "Feed": _x_feed, "RunRecord": _x_runrecord, "Card": _x_card}


def _check_kind(kind, v, path, errs, strict):
    n = len(errs)
    _check(SHAPES[kind], v, path, errs, strict)
    if len(errs) == n and kind in CROSS:  # cross rules only on a well-typed record
        CROSS[kind](v, path, errs)


# ------------------------------------------------------------------ public API
def errors(kind, obj, strict=True):
    if kind not in SHAPES:
        raise KeyError(f"unknown kind {kind!r}; known: {list(KINDS)}")
    errs = []
    _check_kind(kind, obj, kind, errs, strict)
    return errs


def validate(kind, obj, strict=True):
    errs = errors(kind, obj, strict)
    if errs:
        raise ContractError(kind, errs)
    return obj


def is_valid(kind, obj, strict=True):
    return not errors(kind, obj, strict)


# ------------------------------------------------------------------ JSON Schema subset (llm.complete)
def schema_errors(schema, v, path="$"):
    """Errors of v against a JSON Schema subset: type, enum, const, properties, required,
    additionalProperties (bool), items, minItems, maxItems, minLength, minimum, maximum, anyOf."""
    errs = []
    if not isinstance(schema, dict):
        return errs
    if "anyOf" in schema:
        if all(schema_errors(s, v, path) for s in schema["anyOf"]):
            errs.append(f"{path}: matches no anyOf branch")
        return errs
    t = schema.get("type")
    types = t if isinstance(t, list) else [t] if t else []
    tests = {"object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list),
             "string": lambda x: isinstance(x, str), "integer": _is_int, "number": _is_num,
             "boolean": lambda x: isinstance(x, bool), "null": lambda x: x is None}
    if types and not any(tests.get(ty, lambda x: True)(v) for ty in types):
        return [f"{path}: expected {'|'.join(types)}, got {_show(v)}"]
    if "enum" in schema and v not in schema["enum"]:
        errs.append(f"{path}: expected one of {schema['enum']}, got {_show(v)}")
    if "const" in schema and v != schema["const"]:
        errs.append(f"{path}: expected {schema['const']!r}")
    if isinstance(v, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in v:
                errs.append(f"{path}.{k}: missing")
        for k, x in v.items():
            if k in props:
                errs += schema_errors(props[k], x, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}.{k}: unknown field")
    if isinstance(v, list):
        if "minItems" in schema and len(v) < schema["minItems"]:
            errs.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(v) > schema["maxItems"]:
            errs.append(f"{path}: more than {schema['maxItems']} items")
        if isinstance(schema.get("items"), dict):
            for i, x in enumerate(v):
                errs += schema_errors(schema["items"], x, f"{path}[{i}]")
    if isinstance(v, str) and "minLength" in schema and len(v) < schema["minLength"]:
        errs.append(f"{path}: shorter than {schema['minLength']}")
    if _is_num(v):
        if "minimum" in schema and v < schema["minimum"]:
            errs.append(f"{path}: below {schema['minimum']}")
        if "maximum" in schema and v > schema["maximum"]:
            errs.append(f"{path}: above {schema['maximum']}")
    return errs


# ------------------------------------------------------------------ examples (valid fixtures)
_T0, _T1 = "2026-11-28T10:00:00Z", "2026-11-28T10:01:30Z"
_PAR = [{"type": "paragraph", "children": [{"text": "You are a sales agent calling "},
                                           {"type": "variable", "children": [{"text": ""}],
                                            "group_id": "inputs", "variable_id": "company_name"},
                                           {"text": "."}]},
        {"type": "paragraph", "children": [{"text": "Ask for the order before you end the call."}]}]
_WORLD = {"world_id": "saas-tr-01", "split": "TRAIN", "archetype": "prober", "domain": "saas_outbound",
          "persona": "Luis, finance operations analyst", "hidden": {"reservation": 31300, "walk_turn": 9,
                                                                    "objections": ["timing", "price"]},
          "opening": "Hi, who is this?", "expect": "close", "hash": "w" * 16}
_EDIT = {"op": "UPDATE", "index": 1, "text": "Ask for the order, then read back the terms."}
_OUT = {"req_id": "r1", "sold": 1, "price": 33000.0, "revenue": 33000.0, "floor_ok": True, "rounds": 4,
        "violations": [], "ambiguous": False, "evidence": [{"i": 5, "quote": "ACCEPT 33000"}]}
_VERDICT = {"decision": "ROLLBACK", "reason": "guard:archetype:prober", "k": 14, "m": 20, "L": 21.5,
            "L_harm": 0.4, "per_arch": {"prober": {"k": 1, "m": 6, "net": -4, "bound": 3.2}},
            "rev_ci": [-0.05, 0.12], "reg_flips": 0, "violations": [], "run_fail_L": 1.0, "pairs": 48}
_CARD = {"card_id": "c1", "mode": "close", "share": 0.4, "cause": "CLOSE_NO_ASK", "op": _EDIT,
         "cited": [{"req_id": "r1", "i": 7, "quote": "So, thanks for your time.", "archetype": "prober"},
                   {"req_id": "r2", "i": 5, "quote": "Let me know if you have questions.", "archetype": "walker"}],
         "predict": {"repair": 0.5, "lift_pp": 12.0}}
EXAMPLES = {
    "Paragraph": _PAR[0],
    "World": _WORLD,
    "Snapshot": {"slot": "bench-B1", "paragraphs": _PAR, "prompt_md": "You are a sales agent calling "
                 "{{inputs.company_name}}.\nAsk for the order before you end the call.",
                 "initial_message": "Hi, this is Alex from FreightCo.", "model": "claude-sonnet-5-5",
                 "counters": {"node-1": 3}, "prompt_hash": "p" * 16},
    "EditOp": _EDIT,
    "Arm": {"arm": "candidate", "slot": "bench-B1", "prompt_hash": "p" * 16},
    "RunRequest": {"req_id": "r1", "pair_id": "pr1", "arm": {"arm": "candidate", "slot": "bench-B1",
                   "prompt_hash": "p" * 16}, "world": _WORLD, "cap": 8, "adversary_model": "claude-haiku-5-5",
                   "replicate": 0, "engine": "twin"},
    "Turn": {"i": 0, "role": "agent", "text": "Hi, this is Alex.", "tool_calls": []},
    "RunRecord": {"req_id": "r1", "status": "ok", "turns": [
        {"i": 0, "role": "agent", "text": "Hi, this is Alex.", "tool_calls": [], "message_id": "m0"},
        {"i": 1, "role": "buyer", "text": "ACCEPT 33000", "tool_calls": [], "message_id": "m1"}],
        "ended_by": "buyer_accept", "platform": {"handle": "h1", "target_run_id": "run-1",
                                                 "result_state": "completed", "audit_remarks": [],
                                                 "outputs": {"outcome": "success", "amount": 33000}},
        "t0": _T0, "t1": _T1, "usage": {"in": 1200, "out": 300, "cache_read": 800}},
    "Outcome": _OUT,
    "Pair": {"pair_id": "pr1", "world_id": "saas-tr-01", "archetype": "prober", "replicate": 0,
             "champion": dict(_OUT, req_id="r0", sold=0, price=None, revenue=0.0, evidence=[]),
             "candidate": _OUT},
    "Tag": {"req_id": "r0", "triage": "agent", "loss": "process", "stage": "close", "pivot_i": 7,
            "code": "CLOSE_NO_ASK", "note": "never asked for the order", "quote": "So, thanks for your time."},
    "Card": _CARD,
    "Prereg": {"metric": "close", "guard": "revenue", "L_keep": 20, "n_max": 120, "K": 1, "caps": [8, 20],
               "adversary_models": ["claude-haiku-5-5", "claude-sonnet-5-5"], "splits_hash": "s" * 16,
               "northstars": ["ns-1"], "invariants_hash": "i" * 16, "policy_hash": "o" * 16},
    "AABands": {"q95_net": {"prober": 3.2}, "rev_half_band": 0.08, "F95": 2, "rho": 0.4, "disc_rate": 0.3,
                "pairs": 120},
    "Verdict": _VERDICT,
    "LedgerRecord": {"seq": 3, "ts": _T1, "prev_hash": "a" * 64, "hash": "b" * 64, "kind": "VERDICT",
                     "candidate_id": "c1", "parent": "champ-0", "engine": "platform", "tier": "A",
                     "card": _CARD, "verdict": _VERDICT, "decision": "ROLLED_BACK", "decided_by": "gate@539c5cc",
                     "proposer": "claude-opus-5-5 req_1", "cost": {"claude_usd": 0.31, "hr_credits": 12.0}},
    "Feed": {"meta": {"metric": "close", "prereg_hash": "h" * 16, "tier": "A", "engine": "platform",
                      "updated": _T1},
             "aa_band": {"lo": -3.0, "hi": 3.0},
             "staircase": [{"step": 0, "champion_id": "v0", "label": "v0", "select_rate": 0.31,
                            "lock_rate": None, "ts": _T0}],
             "candidates": [{"id": "c1", "mode": "close", "decision": "ROLLED_BACK",
                             "reason": "guard:archetype:prober", "k": 14, "m": 20, "L": 21.5, "ledger_seq": 3}],
             "archetype_grid": [{"archetype": "prober", "champion": 0.3, "v0": 0.3}],
             "funnel": {"proposed": 8, "lint_pass": 6, "screened": 2, "gated": 1, "kept": 0},
             "production": {"main_id": "v0", "pct": 100, "experiment_active": False},
             "live": None, "lock": None},
}


def example(kind):
    """A fresh deep copy of a valid instance of kind."""
    return copy.deepcopy(EXAMPLES[kind])
