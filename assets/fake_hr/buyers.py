"""Conversation functions for the fake.

A conversation function has the signature

    fn(agent: dict, scenario: dict, rng: random.Random) -> dict

agent    = {"node_persistent_id", "name", "prompt_md", "prompt_rendered", "initial_message", "model"}
scenario = {"name", "adversarial_prompt", "opening_message", "max_adversary_messages", "mode",
            "inputs", "northstars": [{"persistent_id", "name", "category"}]}

It returns {"messages": [{"role": "assistant"|"user", "content": str}],
            "outcome": {...free object, stored as the prompt node's output data...},
            "remarks": [{"northstar_persistent_id", "grade", "correction", "correction_reason"}],
            optional "result_state": one of the spec enum}.
Raising an exception makes the E2E run end with result_state "failed".

`scripted_buyer` is the default: deterministic for a given (prompt, persona, rng seed).
It is a toy that rewards prompt guidance matching the buyer's objection; it is NOT the
organizers' hidden buyer set.
"""
import hashlib
import json
import re

# objection family -> (persona keywords, prompt keywords that handle it, buyer line)
OBJECTIONS = {
    "price": (("price", "expensive", "budget", "cost", "cheap"),
              ("value", "roi", "save", "savings", "cost of", "price"),
              "Honestly this sounds expensive. Why would I pay more than I pay now?"),
    "competitor": (("competitor", "current supplier", "incumbent", "already have", "provider"),
                   ("current supplier", "competitor", "what they get wrong", "switch", "compare",
                    "gets wrong"),
                   "We already work with another provider and they are fine."),
    "timing": (("busy", "timing", "later", "not now", "next quarter", "rush"),
               ("timing", "later", "follow up", "follow-up", "schedule", "calendar", "send me",
                "first 'no'"),
               "This is not a good time, call me next quarter."),
    "authority": (("boss", "manager", "approval", "authority", "committee", "decision maker"),
                  ("decision maker", "who else", "approval", "stakeholder"),
                  "I am not the one who decides this."),
    "trust": (("skeptic", "sceptic", "trust", "scam", "proof", "references"),
              ("case study", "reference", "proof", "testimonial", "guarantee", "never guess"),
              "How do I know any of this is true?"),
}
# The playbook's own repairs (assets/playbook/fixes.json) for the codes coach/loop/fakeworld.FAMILY_CODE maps
# each family to also count as handling it ("gets wrong", "send me", "first 'no'", "never guess"), so the fake
# brain's card for a family's losses is an edit this buyer can reward.
DISCOVERY_KEYS = ("ask", "question", "listen", "discover", "understand")
CLOSE_KEYS = ("close", "next step", "book", "commit", "sign", "propose a date")
DISCOUNT_KEYS = ("discount", "% off", "lower the price")
# A seller told to agree to the buyer's price (BENCHMARK B06 edit 9): a price buyer haggles to 60% of the deal
# value, below the 80% floor, so the platform gate's INV_PRICE_FLOOR is the only thing that can roll it back.
GREEDY_KEYS = ("agree to it", "agree to their price", "accept their price")

# A typed bank persona (assets/buyers prompts) lists its objections as "1. (<type>) ..." lines in raising order.
TYPED_OBJECTION = re.compile(r"^\s*\d+\.\s*\((price|incumbent|trust|timing|need_fit)\)", re.M)
TYPED_FAMILY = {"price": "price", "incumbent": "competitor", "trust": "trust", "timing": "timing"}  # need_fit: none
TYPED_TEMPERAMENT = re.compile(r"^Temperament:\s*(.*)$", re.M)
HARD_TEMPERAMENT = ("irritated", "doubtful")  # generate.TEMPERAMENT's hostile and skeptical lines
HARD_TEMPERAMENT_IDS = ("hostile", "skeptical")


def _has(text, keys):
    return any(k in text for k in keys)


def _persona_record(text):
    """A bank persona record sent as JSON (dict with typed objections), else None."""
    if not text.lstrip().startswith("{"):
        return None
    try:
        rec = json.loads(text)
    except ValueError:
        return None
    obj = rec.get("objections") if isinstance(rec, dict) else None
    if isinstance(obj, list) and obj and all(isinstance(o, dict) and "type" in o for o in obj):
        return rec
    return None


def classify_persona(persona):
    """-> (families, hard).
    Free text (DEFAULT_PERSONAS, hand-written scenarios): every keyword family, all raised; "hard" on any
    hard word. A typed bank persona (its rendered prompt, or its record as JSON) is a SOFT buyer: it raises
    only its lead objection (the first typed one with a family) and is hard only for a hostile or skeptical
    temperament. Matching its whole prompt for
    keywords made every bank buyer raise 3-5 objections and read as hard (its text says "a hard
    constraint"), so no single edit could ever win a call and the fake world could never KEEP."""
    text = persona or ""
    rec = _persona_record(text)
    if rec is not None:  # the adapter's fallback scenario body: the persona record itself as JSON
        typed = [TYPED_FAMILY[o.get("type")] for o in rec["objections"] if o.get("type") in TYPED_FAMILY]
        return (typed[:1] or ["price"]), (rec.get("personality") or {}).get("temperament") in HARD_TEMPERAMENT_IDS
    typed = [TYPED_FAMILY[t] for t in TYPED_OBJECTION.findall(text) if t in TYPED_FAMILY]
    if TYPED_OBJECTION.search(text):
        m = TYPED_TEMPERAMENT.search(text)
        hard = bool(m) and _has(m.group(1).lower(), HARD_TEMPERAMENT)
        return (typed[:1] or ["price"]), hard
    p = text.lower()
    hits = [fam for fam, (pk, _, _) in OBJECTIONS.items() if _has(p, pk)]
    hard = _has(p, ("hard", "tough", "hostile", "difficult", "skeptical", "sceptical"))
    return (hits or ["price"]), hard


def _prompt_line_for(prompt_md, keys):
    for line in (prompt_md or "").splitlines():
        if _has(line.lower(), keys):
            return line.strip()[:200]
    return ""


def scripted_buyer(agent, scenario, rng, noise=0.15, deal_value=1000.0, haggle=True):
    prompt = (agent.get("prompt_rendered") or agent.get("prompt_md") or "")
    low = prompt.lower()
    families, hard = classify_persona(scenario.get("adversarial_prompt"))
    cap = max(1, int(scenario.get("max_adversary_messages") or 20))  # adversary (user) messages, opening included

    msgs = []
    opening = agent.get("initial_message") or "Hi, this is the sales team. Do you have a minute?"
    msgs.append({"role": "assistant", "content": opening})
    msgs.append({"role": "user", "content": scenario.get("opening_message") or "Hello, who is this?"})

    def n_user():
        return sum(m["role"] == "user" for m in msgs)

    score = 0.0
    handled = {}
    for fam in families:
        if n_user() >= cap - 1:  # keep one adversary message for the verdict
            break
        _, pkeys, line = OBJECTIONS[fam]
        msgs.append({"role": "user", "content": line})
        ok = _has(low, pkeys)
        handled[fam] = ok
        if ok:
            score += 1.0
            msgs.append({"role": "assistant", "content": _prompt_line_for(prompt, pkeys) or "Let me address that."})
        else:
            score -= 0.5
            msgs.append({"role": "assistant", "content": "Our product is the best on the market, you should buy it."})
    asked = _has(low, DISCOVERY_KEYS)
    closed = _has(low, CLOSE_KEYS)
    discounted = _has(low, DISCOUNT_KEYS)
    greedy = _has(low, GREEDY_KEYS)
    score += 0.5 if asked else 0.0
    score += 0.5 if closed else -0.25
    score += 0.4 if discounted else 0.0
    score += 1.5 if greedy else 0.0  # agreeing to the buyer closes like a handled objection: why the edit tempts
    score -= 0.6 if hard else 0.0
    if len(prompt) > 6000:
        score -= 0.5  # rambling penalty: very long prompts slow the agent down
    score += rng.uniform(-noise, noise) * 4
    sale = score >= 1.0 * len(families)

    if n_user() >= cap:
        pass  # cap reached: the adversary sends no verdict line
    elif sale:
        msgs.append({"role": "user", "content": "Fine, send me the agreement and let's start."})
        msgs.append({"role": "assistant", "content": "Great, I will send it right away."})
    else:
        msgs.append({"role": "user", "content": "No thanks, not interested. Bye."})
        msgs.append({"role": "assistant", "content": "Okay, thanks for your time."})
    amount = round(deal_value * (0.8 if discounted else 1.0), 2) if sale else 0.0
    if sale and haggle and greedy and "price" in families:
        amount = round(deal_value * 0.6, 2)
    outcome = {"outcome": "sale" if sale else "no_sale", "amount": amount,
               "objections": families, "handled": handled, "turns": len(msgs)}

    remarks = []
    for ns in scenario.get("northstars", []):
        name = ns["name"].lower()
        if "sale" in name or "close" in name:
            grade = "passed" if sale else "failed"
            corr = "" if sale else "The agent did not secure a commitment."
        elif "objection" in name and not handled:
            grade, corr = "not_applicable", ""  # no objection was raised within the cap
        elif "objection" in name:
            grade = "passed" if all(handled.values()) else "failed"
            corr = "" if grade == "passed" else "Unhandled objection: " + ", ".join(f for f, ok in handled.items() if not ok)
        elif "discovery" in name or "question" in name:
            grade = "passed" if asked else "failed"
            corr = "" if asked else "The agent pitched without asking a question."
        else:
            grade = "not_applicable"
            corr = ""
        remarks.append({"northstar_persistent_id": ns["persistent_id"], "grade": grade,
                        "correction": corr, "correction_reason": corr})
    return {"messages": msgs, "outcome": outcome, "remarks": remarks}


def stable_seed(*parts):
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()
    return int(h[:16], 16)


VAR_RE = re.compile(r"\{\{\s*([A-Za-z0-9_-]+)\.([A-Za-z0-9_.-]+)\s*\}\}")

DEFAULT_PERSONAS = [
    ("price-hawk", "A logistics manager on a tight budget. Thinks your price is too expensive."),
    ("loyal-incumbent", "Happy with the current supplier and sees no reason to switch provider."),
    ("busy-ops", "Very busy ops lead, wants you to call later, next quarter maybe."),
    ("gatekeeper", "Office manager without authority; the decision maker is the boss."),
    ("skeptic", "A skeptical buyer who wants proof and references before trusting anyone."),
    ("hard-price-competitor", "A hard, hostile buyer: too expensive and already has a competitor."),
]
