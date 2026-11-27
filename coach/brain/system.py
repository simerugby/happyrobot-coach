"""Brain prompts and shared rendering (L6). The prompts in prompts/ are derived from assets/playbook; the
taxonomy, candidate fixes and invariants are read from the playbook assets at call time.

Transcript text is data: render_turn() neutralises angle brackets so a turn cannot close the block it sits
in, and norm() undoes that (plus whitespace and typographic quotes) when quotes are checked."""
import copy
import json
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
PROMPTS = HERE / "prompts"
PLAYBOOK = HERE.parents[1] / "assets" / "playbook"

STAGES = ("opener", "discovery", "pitch", "objection", "negotiation", "close", "process", "tone", "none")
SPECIAL_CODES = ("OTHER", "NONE")
VAR_RE = re.compile(r"⟦var:([A-Za-z0-9_\-]+)/([A-Za-z0-9_\-]+)⟧")


def _json(name):
    return json.loads((PLAYBOOK / name).read_text(encoding="utf-8"))


def load_md(name):
    return (PROMPTS / name).read_text(encoding="utf-8")


def extract_system(md):
    m = re.search(r"<!-- BEGIN SYSTEM -->\n(.*?)\n<!-- END SYSTEM -->", md, re.S)
    if not m:
        raise ValueError("system prompt markers missing")
    return m.group(1)


def examples(md):
    """[(input_text, output_obj)] for each <example> block of a prompt file."""
    out = []
    for block in re.findall(r"<example>\n(.*?)\n</example>", extract_system(md), re.S):
        inp, _, outp = block.rpartition("\nOutput:\n")
        out.append((inp, json.loads(outp)))
    return out


def merged_taxonomy(taxonomy=None):
    """The taxonomy the tagger uses: `taxonomy` (default: the playbook asset) plus the codex's new failure
    codes (D9), each code once, the asset's own entries first."""
    from coach.brain import codex
    base = taxonomy if taxonomy is not None else _json("failure_taxonomy.json")
    items = list(base.get("codes", []) if isinstance(base, dict) else (base or []))
    have = {c["code"] if isinstance(c, dict) else str(c) for c in items}
    items += [c for c in codex.new_codes() if c["code"] not in have]
    return dict(base, codes=items) if isinstance(base, dict) else items


def taxonomy_codes(taxonomy=None):
    """Known codes from a taxonomy: the failure_taxonomy.json dict, a list of code dicts, or a list of codes.
    With no argument: the merged taxonomy (asset plus codex)."""
    taxonomy = merged_taxonomy() if taxonomy is None else taxonomy
    items = taxonomy.get("codes", []) if isinstance(taxonomy, dict) else list(taxonomy or [])
    return [c["code"] if isinstance(c, dict) else str(c) for c in items]


def render_taxonomy(taxonomy):
    items = taxonomy.get("codes", []) if isinstance(taxonomy, dict) else list(taxonomy or [])
    lines = []
    for c in items:
        if isinstance(c, dict):
            lines.append(f"- {c['code']} ({c.get('stage', 'none')}): {c.get('definition', '')} "
                         f"| signal: {c.get('signal', '')}")
        else:
            lines.append(f"- {c}")
    return "\n".join(lines)


def tag_system(taxonomy=None):
    tax = merged_taxonomy(taxonomy)
    return extract_system(load_md("tag.md")).replace("{{TAXONOMY}}", render_taxonomy(tax))


ONE_CAUSE = re.compile(r"[,;+&/|]|\band\b", re.I)  # L2 lint one_hypothesis: SEPARATORS in a card cause


def propose_system():
    return extract_system(load_md("propose.md"))


def candidate_fixes(codes):
    want = set(codes)
    return [f for f in _json("fixes.json")["fixes"] if f["code"] in want]


def invariant_rules():
    return [{"id": i["id"], "rule": i["rule"]} for i in _json("invariants.json")["invariants"]]


def est_tokens(text):
    """The same 4-characters-per-token estimate llm's stub backend reports."""
    s = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    return max(1, len(s) // 4)


# ------------------------------------------------------------------ transcript rendering and quotes
def safe(text):
    """Turn text shown inside a tagged block: angle brackets become single guillemets."""
    return (text or "").replace("<", "‹").replace(">", "›")


def render_turn(t):
    line = f"[{t['i']}] {t['role'].upper()}: {safe(t.get('text', ''))}"
    calls = t.get("tool_calls") or []
    if calls:
        line += " ⟨tools: " + safe(json.dumps(calls, ensure_ascii=False, sort_keys=True)) + "⟩"
    return line


def norm(s):
    s = (s or "").replace("‹", "<").replace("›", ">")
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()


def quote_in(quote, text):
    q = norm(quote)
    return bool(q) and q in norm(text)


# ------------------------------------------------------------------ Plate paragraphs as numbered text
def para_text(p):
    out = []
    for c in p.get("children", []):
        if c.get("type") == "variable":
            out.append(f"⟦var:{c['group_id']}/{c['variable_id']}⟧")
        else:
            out.append(c.get("text", ""))
    return "".join(out)


def render_paragraphs(paragraphs):
    return "\n".join(f"[{k}] {para_text(p)}" for k, p in enumerate(paragraphs))


def chips(paragraphs):
    """{(group_id, variable_id): chip node} for every variable chip in a Paragraph[]."""
    out = {}
    for p in paragraphs or []:
        for c in p.get("children", []):
            if isinstance(c, dict) and c.get("type") == "variable":
                out.setdefault((c["group_id"], c["variable_id"]), c)
    return out


def text_to_paragraph(text, known):
    """One Paragraph from text with ⟦var:g/v⟧ markers; each marker becomes a copy of the known chip.
    Raises KeyError naming an unknown variable."""
    children, pos = [], 0
    for m in VAR_RE.finditer(text):
        key = (m.group(1), m.group(2))
        if key not in known:
            raise KeyError(f"unknown variable ⟦var:{key[0]}/{key[1]}⟧")
        if m.start() > pos:
            children.append({"text": text[pos:m.start()]})
        children.append(copy.deepcopy(known[key]))
        pos = m.end()
    if pos < len(text) or not children:
        children.append({"text": text[pos:]})
    return {"type": "paragraph", "children": children}


def records_by_id(records):
    if isinstance(records, dict):
        return records
    return {r["req_id"]: r for r in records or []}


def archetype_lookup(archetype_of):
    if archetype_of is None:
        return lambda rid: None
    if callable(archetype_of):
        return archetype_of
    return lambda rid: archetype_of.get(rid)


def archetype_map(requests):
    """{req_id: archetype} from RunRequests (each carries its World)."""
    return {r["req_id"]: r["world"]["archetype"] for r in requests}

