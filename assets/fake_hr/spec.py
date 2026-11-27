"""Vendored-spec access: a small JSON-schema validator and a minimal-instance builder.

The schemas come from `spec_ops.json` (built by `tools/slim_spec.py` from
`build/coach/vendor/coach-subset.json`). Only the keywords that file uses are
supported: type, nullable, enum, properties, required, additionalProperties,
items, anyOf, oneOf, allOf, minimum, maximum, minLength, maxLength, format.
Unresolved `$ref`s (x-unresolved) accept any value.
"""
import json
import pathlib
import re
import uuid

HERE = pathlib.Path(__file__).resolve().parent
SPEC_PATH = HERE / "spec_ops.json"
UUID_RE = re.compile(
    r"^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}"
    r"|00000000-0000-0000-0000-000000000000|ffffffff-ffff-ffff-ffff-ffffffffffff)$"
)

_SPEC = None


def ops():
    global _SPEC
    if _SPEC is None:
        _SPEC = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    return _SPEC


def body_schema(op_key):
    rb = ops()[op_key].get("requestBody") or {}
    return (rb.get("content") or {}).get("application/json")


def response_schema(op_key, status):
    r = ops()[op_key].get("responses", {}).get(str(status))
    if not r:
        return None
    return (r.get("content") or {}).get("application/json")


def params(op_key, where):
    return [p for p in ops()[op_key].get("parameters", []) if p.get("in") == where]


# ---------------------------------------------------------------- validation
def _type_ok(t, v):
    if t == "object":
        return isinstance(v, dict)
    if t == "array":
        return isinstance(v, list)
    if t == "string":
        return isinstance(v, str)
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if t == "boolean":
        return isinstance(v, bool)
    if t == "null":
        return v is None
    return True


def validate(v, s, path="$"):
    """Return a list of error strings; empty means valid."""
    if not isinstance(s, dict) or not s or "$ref" in s or s.get("x-unresolved"):
        return []
    if v is None and s.get("nullable"):
        return []
    errs = []
    if "allOf" in s:
        for sub in s["allOf"]:
            errs += validate(v, sub, path)
    for comb in ("anyOf", "oneOf"):
        if comb in s:
            results = [validate(v, sub, path) for sub in s[comb]]
            ok = [r for r in results if not r]
            if not ok:
                best = min(results, key=len)
                return [f"{path}: no {comb} branch matched (closest: {best[:3]})"]
            if comb == "oneOf" and len(ok) > 1 and v is not None:
                pass  # many oneOf branches in the spec overlap; accept the first match
            return errs
    if "enum" in s and v not in s["enum"]:
        return [f"{path}: {v!r} not in enum {s['enum'][:10]}"]
    t = s.get("type")
    if t and not _type_ok(t, v):
        return [f"{path}: expected {t}, got {type(v).__name__}"]
    if isinstance(v, str):
        if "maxLength" in s and len(v) > s["maxLength"]:
            errs.append(f"{path}: longer than {s['maxLength']}")
        if "minLength" in s and len(v) < s["minLength"]:
            errs.append(f"{path}: shorter than {s['minLength']}")
        if s.get("format") == "uuid" and not UUID_RE.match(v):
            errs.append(f"{path}: not a uuid: {v!r}")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in s and v < s["minimum"]:
            errs.append(f"{path}: below minimum {s['minimum']}")
        if "maximum" in s and v > s["maximum"]:
            errs.append(f"{path}: above maximum {s['maximum']}")
    if isinstance(v, dict) and (t == "object" or "properties" in s):
        props = s.get("properties", {})
        for k in s.get("required", []):
            if k not in v:
                errs.append(f"{path}: missing required {k!r}")
        addl = s.get("additionalProperties", True)
        for k, val in v.items():
            if k in props:
                errs += validate(val, props[k], f"{path}.{k}")
            elif addl is False:
                errs.append(f"{path}: unexpected property {k!r}")
            elif isinstance(addl, dict):
                errs += validate(val, addl, f"{path}.{k}")
    if isinstance(v, list) and "items" in s:
        for i, item in enumerate(v):
            errs += validate(item, s["items"], f"{path}[{i}]")
    return errs


# ---------------------------------------------------------- minimal instance
NIL_UUID = "00000000-0000-0000-0000-000000000000"


def minimal(s, ts="2026-11-28T09:00:00.000Z"):
    """Build the smallest value that validates against schema `s`.

    Required properties get type defaults (null when nullable); optional ones are omitted.
    Callers overlay the meaningful fields afterwards.
    """
    if not isinstance(s, dict) or not s or "$ref" in s:
        return None
    if s.get("nullable"):
        return None
    for comb in ("anyOf", "oneOf"):
        if comb in s:
            return minimal(s[comb][0], ts)
    if "allOf" in s:
        out = {}
        for sub in s["allOf"]:
            m = minimal(sub, ts)
            if isinstance(m, dict):
                out.update(m)
        return out
    if "enum" in s:
        return s["enum"][0]
    t = s.get("type")
    if t == "object" or "properties" in s:
        props = s.get("properties", {})
        return {k: minimal(props.get(k, {}), ts) for k in s.get("required", [])}
    if t == "array":
        return []
    if t == "string":
        fmt = s.get("format")
        if fmt == "uuid":
            return NIL_UUID
        if fmt == "date-time":
            return ts
        return ""
    if t in ("integer", "number"):
        lo = s.get("minimum", 0)
        return max(0, lo) if lo <= 0 <= s.get("maximum", 1) else lo
    if t == "boolean":
        return False
    return None


def variant(s, field, value):
    """Pick the oneOf/anyOf branch of `s` whose property `field` has enum [value]."""
    for comb in ("oneOf", "anyOf"):
        for sub in s.get(comb, []):
            if sub.get("properties", {}).get(field, {}).get("enum") == [value]:
                return sub
    raise KeyError(f"no variant with {field}={value}")


def new_uuid(rng):
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _const_fields(s):
    return {k: p["enum"][0] for k, p in s.get("properties", {}).items()
            if isinstance(p, dict) and len(p.get("enum") or []) == 1}


def fit(s, v, ts="2026-11-28T09:00:00.000Z"):
    """Shape value `v` to schema `s`: fill missing required fields with minimal values, drop
    properties the schema forbids, and pick the oneOf/anyOf branch whose constant fields
    (for example `type: prompt`) match `v`."""
    if not isinstance(s, dict) or not s or v is None:
        return v
    alts = s.get("oneOf") or s.get("anyOf")
    if alts:
        if isinstance(v, dict):
            best, best_score = None, -1
            for a in alts:
                if not isinstance(a, dict) or not ("properties" in a or a.get("type") == "object"):
                    continue
                consts = _const_fields(a)
                if any(k in v and v[k] != c for k, c in consts.items()):
                    continue
                score = sum(1 for k in consts if k in v) * 100 + sum(1 for k in v if k in a.get("properties", {}))
                if score > best_score:
                    best, best_score = a, score
            return fit(best, v, ts) if best is not None else v
        if isinstance(v, list):
            arr = next((a for a in alts if isinstance(a, dict) and a.get("type") == "array"), None)
            return fit(arr, v, ts) if arr else v
        return v
    if isinstance(v, dict) and (s.get("type") == "object" or "properties" in s):
        props = s.get("properties", {})
        out = minimal(s, ts) or {}
        addl = s.get("additionalProperties", True)
        req = set(s.get("required", []))
        for k, val in v.items():
            if k in props:
                if val is None and k not in req and not props[k].get("nullable"):
                    out.pop(k, None)  # optional, non-nullable: absent rather than null
                    continue
                out[k] = fit(props[k], val, ts)
            elif addl is not False:
                out[k] = val
        return out
    if isinstance(v, list) and isinstance(s.get("items"), dict):
        return [fit(s["items"], x, ts) for x in v]
    return v
