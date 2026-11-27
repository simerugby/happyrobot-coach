"""Extract the coach-loop subset of the HappyRobot public OpenAPI v2 document.

Usage: python -I extract.py [vendor_dir]
Reads happyrobot-openapi-v2.json, resolves local $refs (cycle-guarded), and
writes coach-subset.json: {"METHOD /path": operation}, each operation carrying
path, method, group, operationId, summary, description, deprecated, tags,
parameters, requestBody (content-type -> schema), responses (code -> schema).
Prints the operation count per group.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

VENDOR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
SPEC = json.loads((VENDOR / "happyrobot-openapi-v2.json").read_text(encoding="utf-8"))
METHODS = ("get", "post", "put", "patch", "delete")

# First matching rule wins. (group, method set or None for all, path regex)
WF = r"^/workflows/\{workflow_id\}"
RULES = [
    ("tokens", None, r"^/(tokens/|api-key/describe$|chat/tokens/|realtime/tokens$|voice/tokens/)"),
    ("usage", None, r"^/billing/usage/"),
    ("e2e-scenarios", None, r"e2e-scenarios"),
    ("custom-evals", None, r"custom-evals"),
    ("node-tests", None, r"node-tests"),
    ("adversarial-tests", None, r"^/adversarial-(tests|suites)"),
    ("test-suites", None, r"test-suites"),
    ("audits", None, WF + r"/audits/|^/audit-remarks/"),
    ("northstars", None, r"northstars"),
    ("experiments", None, WF + r"/experiments|^/experiments/"),
    ("deployments", None, WF + r"/deployment-targets"),
    ("pull-requests", None, WF + r"/pull-requests"),
    ("branches", None, WF + r"/branches|^/branches/"),
    ("versions", None, WF + r"/versions$|^/versions/"),
    ("runs", None, r"^/runs/|" + WF + r"/(runs|cancel-runs)$"),
    ("sessions", None, r"^/sessions/|" + WF + r"/sessions$"),
    ("chat", None, r"^/chat/sessions"),
    ("workflows", {"get"}, r"^/workflows/$"),
    ("workflows", {"get", "patch"}, WF + r"$"),
    ("workflows", None, WF + r"/(publish|unpublish|issues|variables)"),
]


def resolve(node, stack=()):
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/"):
            if ref in stack:
                return {"$ref": ref, "x-recursive": True}
            target = SPEC
            for part in ref[2:].split("/"):
                target = target.get(part.replace("~1", "/").replace("~0", "~")) if isinstance(target, dict) else None
                if target is None:  # dangling ref in the served spec: keep it, flagged
                    return {"$ref": ref, "x-unresolved": True}
            return resolve(target, stack + (ref,))
        return {k: resolve(v, stack) for k, v in node.items()}
    if isinstance(node, list):
        return [resolve(v, stack) for v in node]
    return node


def group_of(method, path):
    for group, methods, rx in RULES:
        if (methods is None or method in methods) and re.search(rx, path):
            return group
    return None


def main():
    out = {}
    for path, item in SPEC["paths"].items():
        shared = item.get("parameters", [])
        for method in METHODS:
            op = item.get(method)
            if op is None:
                continue
            group = group_of(method, path)
            if group is None:
                continue
            op = resolve(op)
            body = op.get("requestBody") or {}
            out[f"{method.upper()} {path}"] = {
                "path": path,
                "method": method.upper(),
                "group": group,
                "operationId": op.get("operationId"),
                "summary": op.get("summary"),
                "description": op.get("description"),
                "deprecated": bool(op.get("deprecated")),
                "tags": op.get("tags", []),
                "parameters": resolve(shared) + op.get("parameters", []),
                "requestBody": {
                    "required": body.get("required", False),
                    "content": {ct: c.get("schema") for ct, c in body.get("content", {}).items()},
                } if body else None,
                "responses": {
                    code: {
                        "description": r.get("description"),
                        "content": {ct: c.get("schema") for ct, c in (r.get("content") or {}).items()},
                    }
                    for code, r in op.get("responses", {}).items()
                },
            }
    (VENDOR / "coach-subset.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    counts = Counter(v["group"] for v in out.values())
    for g, n in sorted(counts.items()):
        print(f"{g}\t{n}")
    print(f"TOTAL\t{len(out)}")


if __name__ == "__main__":
    main()
