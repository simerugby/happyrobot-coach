"""Plate patcher: one EditOp on a Paragraph[], variable chips kept verbatim (L2, CONTRACT "Prompt").

A Paragraph is {type: "paragraph", children: [text leaf | variable chip], ...attrs}. In op text a chip is
written ⟦var:group/var⟧ (what to_text shows); "{{" is refused everywhere, since variables are chips.
apply() never mutates its input; untouched paragraphs come back canonical-equal.
"""
import copy
import difflib
import re

from coach import contracts as C

CHIP_RE = re.compile(r"⟦var:([A-Za-z0-9_\-]+)/([A-Za-z0-9_.\-]+)⟧")  # var ids may be dotted (fake_hr VAR_RE)
ORDINAL_RE = re.compile(r"^\s*\d+[.)](?=\s)")  # a list ordinal is layout, not rule content
HEADING_RE = re.compile(r"^\s*#+\s*\S")
GUARD_RE = re.compile(r"^\s*#+[ \t]*(?:Guardrails|Rules)\b", re.I)
STOP = set("a an the and or but to of in on at for with by from as is are be been you your yours i me my we our "
           "us they them their it its this that these those then than so if when do does not no yes will can "
           "may should would one each".split())
NEGATORS = {"never", "not", "no", "none", "nothing", "nor", "without", "cannot",
            "avoid", "avoids", "refuse", "refuses"}  # plus any "...n't"
CLAUSE_RE = re.compile(r"[;:.!?]+(?=\s|$)|,(?!\d)|\b(?:but|however|then)\b", re.I)


class PromptError(ValueError):
    """An EditOp that cannot be applied: refused, never half-applied."""


# ------------------------------------------------------------------ views
def _par_text(p, chip_fmt):
    out = []
    for c in p.get("children", []):
        if c.get("type") == "variable":
            out.append(chip_fmt % (c.get("group_id"), c.get("variable_id")))
        else:
            out.append(c.get("text", ""))
    return "".join(out)


def to_text(paragraphs):
    """One line per paragraph; a chip shows as ⟦var:group/var⟧."""
    return "\n".join(_par_text(p, "⟦var:%s/%s⟧") for p in paragraphs)


def to_md(paragraphs):
    """The platform's prompt_md form: a chip shows as {{group.var}} (what assets/playbook/lint.py reads)."""
    return "\n".join(_par_text(p, "{{%s.%s}}") for p in paragraphs)


def chips(paragraphs):
    return [c for p in paragraphs for c in p.get("children", []) if c.get("type") == "variable"]


def chip_key(c):
    return f"{c.get('group_id')}/{c.get('variable_id')}"


# ------------------------------------------------------------------ hashes
def _norm(paragraphs):
    """Content only: adjacent leaves with equal marks merge, empty leaves and node ids drop."""
    out = []
    for p in paragraphs:
        row = []
        for c in p.get("children", []):
            if c.get("type") == "variable":
                row.append(["var", c.get("group_id"), c.get("variable_id")])
                continue
            marks = {k: v for k, v in c.items() if k not in ("text", "id")}
            t = c.get("text", "")
            if not t:
                continue
            if row and row[-1][0] == "text" and row[-1][2] == marks:
                row[-1][1] += t
            else:
                row.append(["text", t, marks])
        out.append(row)
    return out


def prompt_hash(paragraphs):
    """sha256 over the prompt's content (text, marks, chips); leaf splits and node ids do not count."""
    return C.canonical_hash(_norm(paragraphs))


def guardrail_section(paragraphs):
    """Indices of every '# Guardrails' / '# Rules' heading and its lines, up to the next heading."""
    out, inside = [], False
    for i, p in enumerate(paragraphs):
        t = _par_text(p, "{{%s.%s}}")
        if HEADING_RE.match(t):
            inside = bool(GUARD_RE.match(t))
        if inside:
            out.append(i)
    return out


def guardrail_hash(paragraphs):
    """sha256 over the guardrail section's content; empty sections hash as an empty list."""
    sec = [paragraphs[i] for i in guardrail_section(paragraphs)]
    while sec and not _norm([sec[-1]])[0]:  # trailing blank lines are layout, not rules
        sec.pop()
    return C.canonical_hash(_norm(sec))


# ------------------------------------------------------------------ parsing op text
def _check_text(text, where):
    if "{{" in text or "}}" in text:
        raise PromptError(f"{where}: contains '{{{{' or '}}}}' (variables are chips, never typed text)")
    rest = CHIP_RE.sub("", text)
    if "⟦" in rest or "⟧" in rest:
        raise PromptError(f"{where}: a malformed chip marker (write ⟦var:group/var⟧)")


def _chip_index(paragraphs):
    idx = {}
    for c in chips(paragraphs):
        idx.setdefault(chip_key(c), c)
    return idx


def parse_line(line, known, attrs=None, keep_id=False):
    """One line of op text -> a Paragraph; a known chip is copied verbatim from the prompt."""
    kids, pos = [], 0
    for m in CHIP_RE.finditer(line):
        if m.start() > pos:
            kids.append({"text": line[pos:m.start()]})
        k = f"{m.group(1)}/{m.group(2)}"
        local = known.get(("local", k))
        node = local.pop(0) if local else known.get(k)
        kids.append(copy.deepcopy(node) if node is not None else
                    {"type": "variable", "children": [{"text": ""}], "group_id": m.group(1), "variable_id": m.group(2)})
        pos = m.end()
    if pos < len(line) or not kids:
        kids.append({"text": line[pos:]})
    drop = ("children",) if keep_id else ("children", "id")
    par = {k: copy.deepcopy(v) for k, v in (attrs or {}).items() if k not in drop}
    par["type"] = "paragraph"
    par["children"] = kids
    return par


def parse_text(text, known=None, attrs=None):
    """Op text -> Paragraph[], one per line; an updated paragraph keeps its attrs (and its id if one line)."""
    _check_text(text, "text")
    lines = text.split("\n")
    return [parse_line(line, known or {}, attrs, keep_id=len(lines) == 1) for line in lines]


def _validate_pars(pars, where):
    errs = []
    if not isinstance(pars, list):
        raise PromptError(f"{where}: expected a Paragraph[]")
    for i, p in enumerate(pars):
        errs += C.errors("Paragraph", p)
    if errs:
        raise PromptError(f"{where}: " + "; ".join(errs[:3]))
    for t in C.text_leaves(pars):
        _check_text(t, where)


# ------------------------------------------------------------------ apply
def apply(paragraphs, op):
    """paragraphs + one EditOp -> new paragraphs. Raises PromptError (a ValueError) on any refused op."""
    if not isinstance(op, dict):
        raise PromptError("op: expected an EditOp dict")
    if isinstance(op.get("text"), str):
        _check_text(op["text"], "op.text")
    errs = C.errors("EditOp", op)
    if errs:
        raise PromptError("op: " + "; ".join(errs[:3]))
    if "paragraphs" in op:
        _validate_pars(op["paragraphs"], "op.paragraphs")
    kind, n = op["op"], len(paragraphs)
    known = _chip_index(paragraphs)
    out = [copy.deepcopy(p) for p in paragraphs]
    if kind == "RESTRUCTURE":
        return copy.deepcopy(op["paragraphs"])
    i = op.get("index")
    if kind == "REMOVE":
        if not 0 <= i < n:
            raise PromptError(f"op.index {i} out of range 0..{n - 1}")
        return out[:i] + out[i + 1:]
    if kind == "UPDATE":
        if not 0 <= i < n:
            raise PromptError(f"op.index {i} out of range 0..{n - 1}")
        old = paragraphs[i]
        if "paragraphs" in op:
            new = copy.deepcopy(op["paragraphs"])
        elif op["text"] == _par_text(old, "⟦var:%s/%s⟧"):
            new = [copy.deepcopy(old)]  # a no-op UPDATE is byte-equal
        else:
            local = dict(known)  # the paragraph's own chips first, in order, then the prompt's
            for c in chips([old]):
                local.setdefault(("local", chip_key(c)), []).append(c)
            new = parse_text(op["text"], local, attrs=old)
        return out[:i] + new + out[i + 1:]
    # ADD: before index, default append
    i = n if i is None else i
    if not 0 <= i <= n:
        raise PromptError(f"op.index {i} out of range 0..{n}")
    new = copy.deepcopy(op["paragraphs"]) if "paragraphs" in op else parse_text(op["text"], known)
    return out[:i] + new + out[i:]


# ------------------------------------------------------------------ change sets
def changed(before, after):
    """(changed paragraph count, removed words, added words) by a paragraph-level diff on content."""
    a = [C.canonical_json(r) for r in _norm(before)]
    b = [C.canonical_json(r) for r in _norm(after)]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    n, rem, add = 0, 0, 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        n += max(i2 - i1, j2 - j1)
        rem += len(to_text(before[i1:i2]).split())
        add += len(to_text(after[j1:j2]).split())
    return n, rem, add


# ------------------------------------------------------------------ restructure rule map
def _tokens(text):
    out = []
    for w in re.findall(r"⟦var:[^⟧]+⟧|\d[\d,.]*\d|\d|[a-z']+", ORDINAL_RE.sub("", text).lower()):
        w = w.strip("'")
        if not w or w in STOP:
            continue
        if not w[0].isdigit() and not w.startswith("⟦") and len(w) > 4:
            w = re.sub(r"(ing|ed|es|s)$", "", w)
        out.append(w)
    return out


def _polar_clauses(text):
    """Per clause, its (token, negated) pairs: a token is negated when its clause holds an odd number of negators."""
    out = []
    for clause in CLAUSE_RE.split(ORDINAL_RE.sub("", text.replace("’", "'"))):
        words = re.findall(r"[a-z']+", clause.lower())
        neg = sum(w in NEGATORS or w.endswith("n't") for w in words) % 2 == 1
        out.append([(w, neg) for w in _tokens(clause)])
    return out


def _polar_tokens(text):
    return [x for c in _polar_clauses(text) for x in c]


def _flips_a_clause(clauses, ts, must):
    """True when some rule clause has its words in the line only under the opposite parity (none kept as is)."""
    for c in clauses:
        words = [x for x in c if x[0] not in must]
        if any((w, not n) in ts for w, n in words) and not any(x in ts for x in words):
            return True
    return False


def rules(paragraphs):
    """The v0 rules a restructure must keep: every non-blank, non-heading paragraph."""
    out = []
    for i, p in enumerate(paragraphs):
        t = _par_text(p, "⟦var:%s/%s⟧").strip()
        if t and not HEADING_RE.match(t):
            out.append((i, t))
    return out


def rule_map(before, after, min_recall=0.5):
    """Map each v0 rule to its best after line: every number and chip kept, content-word recall >= min_recall,
    a content word counting only under the same negation parity, and no line whose words flip one of the rule's
    clauses (a flipped rule, or a rule with its condition kept and its action flipped, does not map).
    -> [{rule_i, rule, line_i|None, line, score}]; line_i None means the rule was dropped."""
    lines = rules(after)
    toks = [(j, t, set(pt), {w for w, _ in pt}) for j, t in lines for pt in [_polar_tokens(t)]]
    out = []
    for i, r in rules(before):
        rc = _polar_clauses(r)
        rt = [x for c in rc for x in c]
        must = {w for w, _ in rt if w[0].isdigit() or w.startswith("⟦")}
        best = (None, "", 0.0)
        for j, t, ts, words in toks:
            if not must <= words or _flips_a_clause(rc, ts, must):
                continue
            hit = sum(x in ts or (x[0] in must and x[0] in words) for x in rt)
            score = (hit / len(rt)) if rt else 1.0
            if score > best[2]:
                best = (j, t, score)
        ok = best[0] is not None and best[2] >= min_recall
        out.append({"rule_i": i, "rule": r, "line_i": best[0] if ok else None, "line": best[1] if ok else "",
                    "score": round(best[2], 3)})
    return out
