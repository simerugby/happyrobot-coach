"""The vendored contract (vendor/coach-subset.json): path matching, body validation, Plate helpers.

op_key(method, path)       -> "METHOD /template" or None
body_errors(op_key, body)  -> list[str] against the operation's requestBody (0 = matches the spec)
response_schema(op_key, status)
spec_hash()                -> sha256 of the vendored subset file
"""
import functools
import hashlib
import json
import pathlib
import re
import urllib.parse

from assets.fake_hr import spec as _spec

ROOT = pathlib.Path(__file__).resolve().parents[2]
SUBSET = ROOT / "vendor" / "coach-subset.json"
VAR_RE = re.compile(r"\{\{\s*([A-Za-z0-9_\-]+)\.([A-Za-z0-9_.\-]+)\s*\}\}")


@functools.lru_cache(maxsize=1)
def ops():
    return json.loads(SUBSET.read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=1)
def spec_hash():
    return hashlib.sha256(SUBSET.read_bytes()).hexdigest()


@functools.lru_cache(maxsize=1)
def _compiled():
    out = []
    for key in ops():
        method, tpl = key.split(" ", 1)
        t = tpl.rstrip("/") or "/"
        rx = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(t))
        literal = len(re.sub(r"\{\w+\}", "", tpl))
        out.append((method, re.compile("^" + rx + "/?$"), key, literal))
    out.sort(key=lambda x: -x[3])  # prefer the most literal template (/deployments/latest over /{id})
    return out


def op_key(method, path):
    p = urllib.parse.urlsplit(path).path
    if p.startswith("/api/v2"):
        p = p[len("/api/v2"):] or "/"
    for m, rx, key, _ in _compiled():
        if m == method.upper() and rx.match(p):
            return key
    return None


def body_schema(key):
    rb = ops()[key].get("requestBody") or {}
    return (rb.get("content") or {}).get("application/json")


def body_errors(key, body):
    s = body_schema(key)
    if s is None:
        return [] if body is None else [f"{key}: the spec declares no body, one was sent"]
    if body is None:
        return [f"{key}: body required"] if (ops()[key].get("requestBody") or {}).get("required") else []
    return _spec.validate(body, s, "body")


def response_schema(key, status):
    r = ops()[key].get("responses", {}).get(str(status))
    return ((r or {}).get("content") or {}).get("application/json")


# ------------------------------------------------------------------ Plate <-> markdown
def md_plate(md):
    paras = []
    for line in (md or "").split("\n"):
        children, pos = [], 0
        for m in VAR_RE.finditer(line):
            if m.start() > pos:
                children.append({"text": line[pos:m.start()]})
            children.append({"type": "variable", "children": [{"text": ""}],
                             "group_id": m.group(1), "variable_id": m.group(2)})
            pos = m.end()
        if pos < len(line) or not children:
            children.append({"text": line[pos:]})
        paras.append({"type": "paragraph", "children": children})
    return paras


def plate_md(plate):
    if plate is None:
        return None
    if isinstance(plate, str):
        return plate
    lines = []
    for p in plate:
        parts = []
        for c in (p.get("children") or []) if isinstance(p, dict) else []:
            if c.get("type") == "variable":
                parts.append("{{%s.%s}}" % (c.get("group_id"), c.get("variable_id")))
            else:
                parts.append(c.get("text", ""))
        lines.append("".join(parts))
    return "\n".join(lines)


def clean_plate(plate):
    """Plate reduced to the contract's Paragraph shape (server-side extras dropped)."""
    out = []
    for p in plate or []:
        ch = []
        for c in p.get("children") or []:
            if c.get("type") == "variable":
                ch.append({"type": "variable", "children": [{"text": ""}], "group_id": c.get("group_id"),
                           "variable_id": c.get("variable_id")})
            else:
                ch.append({"text": c.get("text", "")})
        out.append({"type": "paragraph", "children": ch or [{"text": ""}]})
    return out
