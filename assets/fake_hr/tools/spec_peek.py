"""Print a compact skeleton of operations from the vendored coach-subset.json.

Usage: python -I tools/spec_peek.py "POST /branches/{branch_id}/operations" [depth]
"""
import json, sys, pathlib

SPEC = pathlib.Path(__file__).resolve().parents[3] / "coach" / "vendor" / "coach-subset.json"


def sk(s, depth, ind=""):
    if not isinstance(s, dict) or depth < 0:
        return ind + "…\n"
    out = ""
    for comb in ("anyOf", "oneOf", "allOf"):
        if comb in s:
            out += ind + comb + ":\n"
            for x in s[comb][:6]:
                out += sk(x, depth - 1, ind + "  ")
            return out
    t = s.get("type")
    if "enum" in s:
        return ind + f"{t} enum={s['enum'][:12]}\n"
    if t == "object" or "properties" in s:
        req = set(s.get("required", []))
        for k, v in list(s.get("properties", {}).items())[:40]:
            if isinstance(v, dict) and ("properties" in v or v.get("type") in ("object", "array") or any(c in v for c in ("anyOf", "oneOf"))):
                out += ind + f"{k}{'*' if k in req else ''}: {v.get('type','')}\n" + sk(v.get("items", v) if v.get("type") == "array" else v, depth - 1, ind + "  ")
            else:
                d = {kk: v.get(kk) for kk in ("type", "enum", "default", "maximum", "minimum", "maxLength", "format") if isinstance(v, dict) and kk in v}
                out += ind + f"{k}{'*' if k in req else ''}: {d}\n"
        return out
    if t == "array":
        return ind + "[]\n" + sk(s.get("items", {}), depth - 1, ind + "  ")
    return ind + f"{t}\n"


d = json.loads(SPEC.read_text(encoding="utf-8"))
depth = int(sys.argv[2]) if len(sys.argv) > 2 else 3
for key in sys.argv[1].split("|"):
    op = d[key]
    print("=====", key, "::", (op.get("summary") or "")[:100])
    print("desc:", (op.get("description") or "")[:600].replace("\n", " "))
    for p in op.get("parameters", []):
        s = dict(p.get("schema", {})); s.pop("pattern", None); print("  param", p.get("in"), p.get("name"), p.get("required"), json.dumps(s)[:120])
    rb = op.get("requestBody")
    if rb:
        sch = next(iter(rb.get("content", {}).values()), {})
        print(" BODY:")
        print(sk(sch, depth, "   "), end="")
    for code, r in op.get("responses", {}).items():
        sch = next(iter((r.get("content") or {}).values()), {})
        print(f" RESP {code}:")
        if code.startswith("2"):
            print(sk(sch, depth, "   "), end="")
