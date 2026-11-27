"""Playbook loader and helpers for the coach adapter (stdlib only).

Load:      load() -> {"taxonomy", "fixes", "invariants", "diagnose_md", "propose_md"}
Prompts:   diagnose_system(pb), propose_system(pb), render_call(call, policy), render_proposal_input(...)
Outputs:   parse_json(text), validate(obj, schema), validate_diagnosis(obj, call, pb), validate_proposal(obj, prompt, pb)
Edits:     apply_diff(prompt, diff) -> new prompt (raises ValueError if 'find' is absent or not unique)
Model:     call_claude(system, user) -> raw text, subscription auth only, API-key env vars stripped
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = "claude-haiku-5-5"


def _read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


def load():
    return {
        "taxonomy": json.loads(_read("failure_taxonomy.json")),
        "fixes": json.loads(_read("fixes.json")),
        "invariants": json.loads(_read("invariants.json")),
        "diagnose_md": _read("diagnose_prompt.md"),
        "propose_md": _read("propose_prompt.md"),
    }


def extract_system(md):
    m = re.search(r"<!-- BEGIN SYSTEM -->\n(.*?)\n<!-- END SYSTEM -->", md, re.S)
    if not m:
        raise ValueError("system prompt markers missing")
    return m.group(1)


def extract_schema(md):
    m = re.search(r"## Output schema\s*```json\n(.*?)\n```", md, re.S)
    if not m:
        raise ValueError("output schema block missing")
    return json.loads(m.group(1))


def extract_examples(md):
    """Return [(input_text, output_obj)] for each <example> block inside the system prompt."""
    out = []
    for block in re.findall(r"<example>\n(.*?)\n</example>", extract_system(md), re.S):
        inp, _, outp = block.rpartition("\nOutput:\n")
        out.append((inp, json.loads(outp)))
    return out


def codes(pb):
    return [c["code"] for c in pb["taxonomy"]["codes"]]


def render_taxonomy(pb):
    return "\n".join(f"- {c['code']} ({c['stage']}): {c['definition']} | signal: {c['signal']}"
                     for c in pb["taxonomy"]["codes"])


def diagnose_system(pb):
    return extract_system(pb["diagnose_md"]).replace("{{TAXONOMY}}", render_taxonomy(pb))


def propose_system(pb):
    return extract_system(pb["propose_md"])


def transcript_lines(turns):
    return [f"T{i + 1} {t['speaker'].upper()}: {t['text']}" for i, t in enumerate(turns)]


def render_call(call, policy=None):
    parts = [f'<call id="{call["call_id"]}" outcome="{call.get("outcome", "lost")}">']
    if policy:
        parts.append(_policy_line(policy))
    parts += ["<transcript>", *transcript_lines(call["turns"]), "</transcript>", "</call>"]
    return "\n".join(parts)


def _policy_line(policy):
    keys = ("floor_price", "list_price", "max_discount_pct", "price_ladder", "fact_sheet")
    return "<policy>" + "; ".join(f"{k}: {policy[k]}" for k in keys if policy.get(k) is not None) + "</policy>"


def render_proposal_input(clusters, current_prompt, ledger, pb, top=3, policy=None):
    """policy carries the fact sheet: the proposer may only use facts from the prompt or the fact sheet."""
    top_codes = [c["code"] for c in clusters[:top]]
    fixes = [f for f in pb["fixes"]["fixes"] if f["code"] in top_codes]
    invs = [{"id": i["id"], "rule": i["rule"]} for i in pb["invariants"]["invariants"]]
    return (f"<clusters>{json.dumps(clusters)}</clusters>\n<current_prompt>\n{current_prompt}\n</current_prompt>\n"
            + (_policy_line(policy) + "\n" if policy else "")
            + f"<ledger>{json.dumps(ledger)}</ledger>\n<candidate_fixes>{json.dumps(fixes)}</candidate_fixes>\n"
            f"<invariants>{json.dumps(invs)}</invariants>")


def parse_json(text):
    """First top-level JSON object in text (tolerates prose or code fences around it)."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in output")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    return obj


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "number": (int, float), "integer": int}


def validate(obj, schema, path="$"):
    """Minimal JSON-schema subset: type, required, properties, items, enum, minimum, maximum."""
    errs = []
    t = schema.get("type")
    if t:
        ok = isinstance(obj, _TYPES[t]) and not (t in ("integer", "number") and isinstance(obj, bool))
        if not ok:
            return [f"{path}: expected {t}, got {type(obj).__name__}"]
    if "enum" in schema and obj not in schema["enum"]:
        errs.append(f"{path}: {obj!r} not in {schema['enum']}")
    if "minimum" in schema and obj < schema["minimum"]:
        errs.append(f"{path}: {obj} < {schema['minimum']}")
    if "maximum" in schema and obj > schema["maximum"]:
        errs.append(f"{path}: {obj} > {schema['maximum']}")
    if t == "object":
        errs += [f"{path}: missing {k}" for k in schema.get("required", []) if k not in obj]
        for k, sub in schema.get("properties", {}).items():
            if k in obj:
                errs += validate(obj[k], sub, f"{path}.{k}")
    if t == "array" and "items" in schema:
        for i, item in enumerate(obj):
            errs += validate(item, schema["items"], f"{path}[{i}]")
    return errs


def _norm(s):
    return re.sub(r"\s+", " ", s.replace("’", "'")).strip().lower()


def validate_diagnosis(obj, turns, pb):
    """Schema plus consistency: codes known, primary in list, agent_fault matches triage, quotes verbatim."""
    errs = validate(obj, extract_schema(pb["diagnose_md"]))
    if errs:
        return errs
    known = set(codes(pb)) | {"OTHER", "NONE"}
    errs += [f"unknown code {c}" for c in obj["failure_codes"] + [obj["primary_code"]] if c not in known]
    if obj["agent_fault"] != (obj["triage"] == "agent_fault"):
        errs.append("agent_fault does not match triage")
    if obj["agent_fault"] and obj["primary_code"] not in obj["failure_codes"]:
        errs.append("primary_code not in failure_codes")
    if not obj["agent_fault"] and (obj["failure_codes"] or obj["primary_code"] != "NONE"):
        errs.append("a non-agent-fault call must have failure_codes [] and primary_code NONE")
    if obj["agent_fault"]:
        lt = obj["losing_turn"]
        if not (1 <= lt <= len(turns)) or turns[lt - 1]["speaker"] != "agent":
            errs.append(f"losing_turn T{lt} is not an agent turn")
        if not any(e["speaker"] == "agent" for e in obj["evidence"]):
            errs.append("agent_fault needs an evidence quote from an agent turn")
    for e in obj["evidence"]:
        n = e["turn"]
        if not _norm(e["quote"]):
            errs.append(f"evidence quote for T{n} is empty")
        elif not (1 <= n <= len(turns)) or _norm(e["quote"]) not in _norm(turns[n - 1]["text"]):
            errs.append(f"evidence quote not verbatim in T{n}: {e['quote'][:40]!r}")
        elif turns[n - 1]["speaker"] != e["speaker"]:
            errs.append(f"evidence T{n} speaker is {turns[n - 1]['speaker']}, not {e['speaker']}")
    return errs


def validate_proposal(obj, current_prompt, pb):
    errs = validate(obj, extract_schema(pb["propose_md"]))
    if errs:
        return errs
    inv_ids = {i["id"] for i in pb["invariants"]["invariants"]}
    errs += [f"unknown invariant {i}" for i in obj["invariants_touched"] if i not in inv_ids]
    if obj["target_code"] not in codes(pb):
        errs.append(f"unknown target_code {obj['target_code']}")
    fix_ids = {f["fix_id"] for f in pb["fixes"]["fixes"]}
    if obj["fix_id"] != "CUSTOM" and obj["fix_id"] not in fix_ids:
        errs.append(f"unknown fix_id {obj['fix_id']} (use a candidate fix_id or CUSTOM)")
    try:
        apply_diff(current_prompt, obj["diff"])
    except ValueError as e:
        errs.append(str(e))
    return errs


def apply_diff(prompt, diff):
    find = diff["find"]
    n = prompt.count(find)
    if n != 1:
        raise ValueError(f"diff.find occurs {n} times in the prompt (must be exactly 1)")
    if diff["op"] == "replace":
        return prompt.replace(find, diff["text"], 1)
    if diff["op"] == "insert_after":
        i = prompt.index(find) + len(find)
        line_end = prompt.find("\n", i)
        i = len(prompt) if line_end < 0 else line_end
        return prompt[:i] + "\n" + diff["text"] + prompt[i:]
    raise ValueError(f"unknown op {diff['op']}")


# ---- model calls (subscription auth only) ----
def _claude():
    return shutil.which("claude") or os.path.expanduser("~/.local/bin/claude.exe")


def _env():
    return {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}


def auth_method():
    p = subprocess.run([_claude(), "auth", "status"], env=_env(), capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    try:
        return json.loads(p.stdout).get("authMethod")
    except ValueError:
        return None


def call_claude(system, user, model=MODEL, timeout=180):
    """One `claude -p` call with the spike's minimal flags, run from an empty temp dir. Returns result text."""
    flags = ["-p", "--model", model, "--system-prompt", system, "--effort", "low", "--tools", "",
             "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
             "--no-session-persistence", "--output-format", "json"]
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run([_claude()] + flags, input=user, cwd=cwd, env=_env(), capture_output=True,
                           text=True, encoding="utf-8", timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"claude exit {p.returncode}: {p.stderr[-300:]}")
    d = json.loads(p.stdout)
    if d.get("is_error"):
        raise RuntimeError(f"claude error: {str(d.get('result'))[:300]}")
    return d.get("result", "")
