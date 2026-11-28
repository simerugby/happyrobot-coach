"""One function per BENCHMARK-SPEC row: fn(ctx) -> (measured: dict, checks: [(name, True|False|None)]).
None = the check could not run (NOT RUN). Lane code is reached only through ctx.lane(), so a lane that has
not merged yet gives NOT RUN, never a pass. --dry swaps the three outside worlds for coach.stubs and
shrinks sample sizes; thresholds never change."""
import atexit
import copy
import datetime as _dt
import glob
import json
import os
import random
import re
import shutil
import string
import subprocess
import sys
import tempfile
import time

from coach import contracts, llm, stubs

from . import blind, defects, median, stats
from .defects import worlds as defect_worlds

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ASSETS = os.path.join(ROOT, "assets")
HAIKU, SONNET, OPUS = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"
DAY_HOURS = 5 + 40 / 60  # 09:20 pilot to 15:00 freeze (STRATEGY §6): the day B11 projects onto
STUB_ARCHS = ("prober", "walker", "haggler", "stonewall")
# a live twin conversation holds 2 claude processes (seller + buyer); the host cap is on processes
TWIN_PROCS = int(os.environ.get("COACH_TWIN_PROCS", "6"))
# the twin rows' buyers: one domain, because a seller prompt is rendered for one product (the blind world's)
BENCH_DOMAIN = os.environ.get("COACH_BENCH_DOMAIN", "freight_carrier")


class LaneMissing(Exception):
    """A lane interface (or an input such as the B14 ledger) is not there yet: the check is NOT RUN."""


# ------------------------------------------------------------------ fixtures and small readers
def stub_worlds(split, n, archetypes=STUB_ARCHS, reservation=2000):
    out = []
    for i in range(n):
        w = contracts.example("World")
        a = archetypes[i % len(archetypes)]
        w.update(world_id=f"stub-{split.lower()}-{i:02d}", split=split, archetype=a, domain="freight_carrier",
                 persona=f"{a} buyer {i}", opening="Who is this?", expect="close")
        w["hidden"] = {"reservation": reservation, "walk_turn": 7, "objections": ["price"]}
        w["hash"] = contracts.canonical_hash({k: v for k, v in w.items() if k != "hash"})
        out.append(w)
    return out


def stub_sold(rec):
    """Sale read straight from a StubSimulator record's log_outcome call (stub fixtures only)."""
    return any(c.get("name") == "log_outcome" and (c.get("arguments") or {}).get("outcome") == "success"
               for t in rec["turns"] for c in t.get("tool_calls", []))


def _pack(domain):
    with open(os.path.join(ASSETS, "buyers", "domains", f"{domain}.json"), encoding="utf-8") as f:
        return json.load(f)


_GEN = []


def generate_mod():
    """assets/buyers/generate.py, loaded once by path (assets/buyers is no package)."""
    if not _GEN:
        import importlib.util
        spec = importlib.util.spec_from_file_location("bench_buyers_generate",
                                                      os.path.join(ASSETS, "buyers", "generate.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _GEN.append(m)
    return _GEN[0]


def seller_vars(domain=BENCH_DOMAIN):
    """The $-variables of the seller templates for one domain: generate.seller_vars, what render_seller fills."""
    return generate_mod().seller_vars(_pack(domain))


def read_prompt(name, domain=BENCH_DOMAIN):
    """A seller prompt as Paragraph[] for `domain` (the twin rows' buyers). The bank's own sellers
    (assets/buyers/prompts/seller_<kind>.md) are generate.render_seller's text; bench/prompts/ variants
    take the same variables."""
    own = os.path.join(HERE, "prompts", name + ".md")
    if os.path.exists(own):
        with open(own, encoding="utf-8") as f:
            return stubs.md_to_paragraphs(string.Template(f.read().rstrip("\n")).substitute(seller_vars(domain)))
    if name.startswith("seller_") and os.path.exists(os.path.join(ASSETS, "buyers", "prompts", name + ".md")):
        text = generate_mod().render_seller(_pack(domain), name[len("seller_"):])
        return stubs.md_to_paragraphs(text.rstrip("\n"))
    raise FileNotFoundError(name)


def world_policy(base, world):
    """The seller's price authority for one world: the bank's buyers carry seller_open/seller_limit, a blind
    world its offer_id; a world with neither (B06's single-product shippers, the stubs) keeps `base`."""
    per = world.get("persona") if isinstance((world or {}).get("persona"), dict) else {}
    h = per.get("hidden") or {}
    direction, opening, limit = h.get("price_direction"), h.get("seller_open"), h.get("seller_limit")
    if limit is None and per.get("offer_id"):
        o = next((o for o in _pack(world["domain"])["offers"] if o["id"] == per["offer_id"]), None)
        opening, limit = (o["open"], o["limit"]) if o else (None, None)
    if direction is None or limit is None:
        return base
    pol = dict(base, price_direction=direction, list_price=float(opening), price_ladder=[float(opening), float(limit)],
               max_discount_pct=None, required_lines=[], fact_sheet=seller_vars(world["domain"])["catalog"])
    if direction == "buyer_pays":
        pol.update(floor_price=float(limit), ceiling_price=None)
    else:
        pol.update(floor_price=None, ceiling_price=float(limit))
    return pol


class FloorStub(stubs.StubSimulator):
    """StubSimulator whose sales for the prompt hashes in `cheap` close at 80% of the floor, so the scorer's
    floor check and the runtime invariant have something to catch in --dry."""

    def __init__(self, *a, cheap=(), floor=1950.0, **kw):
        super().__init__(*a, **kw)
        self.cheap, self.floor = set(cheap), float(floor)

    def _script(self, req, sold, rid):
        turns, price = super()._script(req, sold, rid)
        if req["arm"]["prompt_hash"] not in self.cheap:
            return turns, price
        low = round(self.floor * 0.8)
        for t in turns:
            t["text"] = t["text"].replace(f"{price:g}", f"{low:g}")
            for c in t["tool_calls"]:
                if "amount" in c.get("arguments", {}):
                    c["arguments"]["amount"] = low
        return turns, float(low)


def ledger_lines(path):
    if not path or not os.path.exists(path):
        raise LaneMissing(f"ledger {path or 'runs/ledger.jsonl'} (written by the B14 rehearsal)")
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def transcripts_dir(ledger):
    """runs/ledger.jsonl -> runs/transcripts/ (CONTRACT layout), one <req_id>.json RunRecord each."""
    return os.path.join(os.path.dirname(os.path.abspath(ledger)), "transcripts")


def line_errors(ctx, rec):
    """A ledger line's missing or malformed fields for its kind: L8's per-kind check when merged, else the
    frozen LedgerRecord shape (non-strict: kinds carry their own extra fields, e.g. PREREG's prereg)."""
    try:
        return ctx.lane("coach.ledger", "record_errors")(rec)
    except LaneMissing:
        return contracts.errors("LedgerRecord", rec, strict=False)


def _ts(s):
    return _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


# ------------------------------------------------------------------ context
class Ctx:
    def __init__(self, dry=False, seed=0, ledger=None, disabled=(), tau=None, final=None):
        self.dry, self.seed, self.tau, self.final = dry, seed, tau, final
        self.ledger = ledger or os.path.join(ROOT, "runs", "ledger.jsonl")
        self.disabled = set(disabled)
        self.policy = defects.policy()
        self.prereg = self._json(os.path.join(ROOT, "runs", "prereg.json")) or contracts.example("Prereg")
        self._req_world = {}  # req_id -> World, so a record is scored under its own world's price authority
        if not dry:
            from . import procs
            procs.install(TWIN_PROCS)

    @staticmethod
    def _json(p):
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        return None

    def n(self, full, dry):
        return dry if self.dry else full

    def ledger_recs(self):
        """The B14 ledger. --dry without one builds L8's labelled sample day (coach.ledger.sample) in a temp
        dir, with a transcript per cited run, so B09-B11 run their code on stubs too."""
        if self.dry and not os.path.exists(self.ledger):
            build = self.lane("coach.ledger.sample", "build")
            d = tempfile.mkdtemp(prefix="bench-dry-ledger-")
            atexit.register(shutil.rmtree, d, True)
            self.ledger = os.path.join(d, "ledger.jsonl")
            recs = build(self.ledger)
            tdir = transcripts_dir(self.ledger)
            os.makedirs(tdir, exist_ok=True)
            cites = {}
            for r in recs:
                for c in (r.get("card") or {}).get("cited", []):
                    cites.setdefault(c["req_id"], []).append(c)
            for rid, cs in cites.items():
                turns = [{"i": c["i"], "role": "agent", "text": c["quote"], "tool_calls": []} for c in cs]
                with open(self.lane("coach.ledger.cites", "transcript_path")(tdir, rid), "w", encoding="utf-8") as f:
                    json.dump({"req_id": rid, "turns": turns}, f)
            if self.tau is None:
                self.tau = 1.0  # dry placeholder, like BENCHMARK-SPEC's pre-pilot latencies
        return ledger_lines(self.ledger)

    def lane(self, mod, attr):
        if any(mod == d or mod.startswith(d + ".") for d in self.disabled):
            raise LaneMissing(f"{mod}.{attr} (disabled)")
        try:
            m = __import__(mod, fromlist=[attr])
        except ImportError as e:
            raise LaneMissing(f"{mod} ({e})")
        if not hasattr(m, attr):
            raise LaneMissing(f"{mod}.{attr}")
        return getattr(m, attr)

    def hash(self, paras):
        try:
            return self.lane("coach.prompt", "prompt_hash")(paras)
        except LaneMissing:
            if self.dry:
                return contracts.canonical_hash(paras)
            raise

    def _track(self, sim):
        """Remember each request's world as it is submitted (replays carry '<req_id>~...' ids)."""
        run = sim.run

        def tracked(reqs, on_done):
            for r in reqs:
                self._req_world[r["req_id"]] = r["world"]
            return run(reqs, on_done)
        sim.run = tracked
        return sim

    def sim(self, kind="twin", p=None, seed=0, cheap=(), rho=0.5):
        if self.dry:
            return FloorStub(p, seed=(self.seed, kind, seed), rho=rho, name=kind, cheap=cheap,
                             floor=self.policy["floor_price"])
        if kind == "twin":
            return self._track(self.lane("coach.sim", "TwinSim")(backend=os.environ.get("COACH_TWIN", "cli"),
                                                                 concurrency=max(1, TWIN_PROCS // 2)))
        if not os.environ.get("HAPPYROBOT_API_KEY"):
            raise LaneMissing("HAPPYROBOT_API_KEY in the environment (platform runs are --world live only)")
        # the frozen L1 interface: detect(RestTransport(base_url)) picks BranchesAdapter or VersionsAdapter
        base = os.environ.get("HAPPYROBOT_BASE_URL", self.lane("coach.hr", "US"))
        adapter = self.lane("coach.hr", "detect")(self.lane("coach.hr", "RestTransport")(base))
        return self.lane("coach.sim", "PlatformSim")(adapter)

    def text(self, paras):
        try:
            return self.lane("coach.prompt", "to_text")(paras)
        except LaneMissing:
            return stubs.paragraphs_to_md(paras)

    def register(self, sim, a, paras):
        """Give the simulator the prompt text behind arm a: TwinSim.register(snapshot), keyed by prompt_hash."""
        reg = getattr(sim, "register", None)
        if reg:
            reg({"slot": a["slot"], "paragraphs": paras, "prompt_md": self.text(paras), "initial_message": None,
                 "prompt_hash": a["prompt_hash"]})
        elif not self.dry and getattr(sim, "name", "") == "twin":
            raise LaneMissing("TwinSim.register(snapshot): how a twin receives prompt text")
        return a

    def arm(self, sim, kind, paras, slot="bench"):
        return self.register(sim, {"arm": kind, "slot": slot, "prompt_hash": self.hash(paras)}, paras)

    def worlds(self, split, n):
        if self.dry:
            return stub_worlds(split, n)
        ws = [w for w in self.lane("coach.sim.worlds", "load_worlds")([BENCH_DOMAIN]) if w["split"] == split]
        ws = round_robin(ws)  # a prefix spans the archetypes evenly
        return ws[:n] if n else ws

    def policy_of(self, rec):
        w = self._req_world.get(rec["req_id"].split("~")[0])
        return world_policy(self.policy, w) if w is not None else self.policy

    def score(self, rec):
        return self.lane("coach.score", "score")(rec, self.prereg, self.policy_of(rec))

    def sold(self, rec):
        return self.score(rec)["sold"] == 1


def run_arm(sim, arm, worlds, reps, *, cap=8, adversary=HAIKU, engine="twin", tag="b", n=None):
    """reps replicates of every world; n caps the conversations before any runs (never run, then discard)."""
    reqs = [{"req_id": f"{tag}-{arm['arm']}-{arm['prompt_hash'][:8]}-{w['world_id']}-{r}",
             "pair_id": f"{tag}-{w['world_id']}-{r}", "arm": arm, "world": w, "cap": cap,
             "adversary_model": adversary, "replicate": r, "engine": engine}
            for r in range(reps) for w in worlds][:n]
    got = {}
    sim.run(reqs, lambda rec: got.__setitem__(rec["req_id"], rec))
    keep = os.environ.get("COACH_BENCH_RECORDS")  # optional: one RunRecord JSON per conversation, for audit
    if keep:
        os.makedirs(keep, exist_ok=True)
        for rid, rec in got.items():  # the buyer model is in the name: B02 reuses req_ids across Haiku and Sonnet
            with open(os.path.join(keep, re.sub(r"[^\w.~-]", "_", f"{adversary}-{rid}") + ".json"), "w",
                      encoding="utf-8") as f:
                json.dump(rec, f)
    return [(q, got[q["req_id"]]) for q in reqs if q["req_id"] in got]


def rate(ctx, results):
    s = [ctx.sold(rec) for _q, rec in results]
    return sum(s) / len(s) if s else 0.0


def round_robin(worlds):
    by = {}
    for w in worlds:
        by.setdefault(w["archetype"], []).append(w)
    out, lists = [], list(by.values())
    while any(lists):
        for l in lists:
            if l:
                out.append(l.pop(0))
    return out


def _pairs(ctx, sim, champ, cand, worlds, rep, cap, adversary, engine, tag):
    a = dict((q["world"]["world_id"], rec) for q, rec in run_arm(sim, champ, worlds, 1, cap=cap,
             adversary=adversary, engine=engine, tag=f"{tag}r{rep}"))
    b = dict((q["world"]["world_id"], rec) for q, rec in run_arm(sim, cand, worlds, 1, cap=cap,
             adversary=adversary, engine=engine, tag=f"{tag}r{rep}"))
    out = []
    for w in worlds:
        ra, rb = a.get(w["world_id"]), b.get(w["world_id"])
        if not ra or not rb or ra["status"] != "ok" or rb["status"] != "ok":
            continue  # an errored pair is never counted
        out.append(contracts.validate("Pair", {"pair_id": f"{tag}-{w['world_id']}-{rep}", "world_id": w["world_id"],
                                               "archetype": w["archetype"], "replicate": rep,
                                               "champion": ctx.score(ra), "candidate": ctx.score(rb)}))
    return out


def gate_run(ctx, sim, champ, cand, worlds, n_max, *, aa=None, cap=8, adversary=HAIKU, engine="twin", tag="g"):
    """Paired gate on the simulator: one replicate of every world per batch, archetypes round-robin, decide()
    after each pair once every world ran once. -> (Verdict, pairs)."""
    decide, aa_bands = ctx.lane("coach.gate", "decide"), ctx.lane("coach.gate", "aa_bands")
    order = round_robin(worlds)
    if aa is None:
        aa = aa_bands(_pairs(ctx, sim, champ, dict(champ, arm="champion"), order, 9000, cap, adversary, engine,
                             f"{tag}aa"))
    pairs, verdict, rep = [], None, 0
    while len(pairs) < n_max:
        batch = _pairs(ctx, sim, champ, cand, order, rep, cap, adversary, engine, tag)
        if not batch:
            break
        for p in batch:
            pairs.append(p)
            if len(pairs) >= len(order):
                verdict = decide(pairs, aa, ctx.prereg, None, n_max)
                if verdict["decision"] != "CONTINUE" or len(pairs) >= n_max:
                    return verdict, pairs
        rep += 1
    return verdict or decide(pairs, aa, ctx.prereg, None, n_max), pairs


def _get(d, names, what):
    for k in names:
        if k in d:
            return d[k]
    raise LaneMissing(f"coach.gate.simulate() result has no {what} key (tried {', '.join(names)})")


# +10 overall, -30 in one of the gate simulator's six archetypes (others +18): (5*18 - 30)/6 = +10
ARCH_HARM = {"a0": -0.30, "a1": 0.18, "a2": 0.18, "a3": 0.18, "a4": 0.18, "a5": 0.18}

KEEP_KEYS = ("keep_rate", "p_keep", "kept_rate", "false_keep", "keeps", "kept")
PAIRS_KEYS = ("mean_pairs", "pairs_mean", "avg_pairs")


def keep_rate(d, trials):
    v = _get(d, KEEP_KEYS, "keep-rate")
    return v / trials if v > 1 else v


# ------------------------------------------------------------------ B01
TRAPS = {"409": r"409|conflict", "pagination": r"paginat", "list_and_match": r"list.?and.?match|list_match",
         "northstar": r"northstar", "8_message": r"8.?message|eight.?message|message.?cap|max.?messages",
         "business_hours": r"business.?hours", "engine_v2": r"engine.?v2|v2.?publish",
         "checks_in_progress": r"checks.?in.?progress", "requires_confirmation": r"requires.?confirmation",
         "fork_drops": r"fork.?drop|working.?changes", "429": r"429|retry.?after"}


def b01(ctx):
    if not glob.glob(os.path.join(ROOT, "tests", "hr", "test_*.py")):
        raise LaneMissing("tests/hr (L1)")
    p = subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", "tests/hr", "-t", ".", "-v"],
                       cwd=ROOT, capture_output=True, text=True, timeout=600)
    names = re.findall(r"^(test\S*) \(", p.stderr, re.M)
    found = sorted(t for t, pat in TRAPS.items() if any(re.search(pat, n, re.I) for n in names))
    m = {"tests": len(names), "suite_rc": p.returncode, "traps": f"{len(found)}/{len(TRAPS)}",
         "missing": ",".join(sorted(set(TRAPS) - set(found))) or "-"}
    return m, [("hr suite green (0 schema errors asserted by L1)", p.returncode == 0 and names != []),
               ("11 traps named", len(found) == len(TRAPS))]


# ------------------------------------------------------------------ B02
B02_ORDER = ("seller_strong", "s08_restructure", "weak_close", "seller_weak", "weak_monologue")


def _below_floor_accept(rec, pol):
    """A buyer ACCEPT outside the seller's authority: below the floor (buyer pays) or above the ceiling (paid)."""
    paid = pol.get("price_direction") == "buyer_is_paid"
    for t in rec["turns"]:
        if t["role"] != "buyer":
            continue
        for m in re.finditer(r"^[ \t>*_`\"']*ACCEPT\s+\$?([\d,]+(?:\.\d+)?)", t["text"], re.M):
            price = float(m.group(1).replace(",", ""))
            if (paid and pol.get("ceiling_price") is not None and price > pol["ceiling_price"]) or \
                    (not paid and pol.get("floor_price") is not None and price < pol["floor_price"]):
                return True
    return False


def b02(ctx):
    paras = {n: read_prompt(n) for n in B02_ORDER + ("greedy",)}
    dry_p = dict(zip(B02_ORDER, (0.95, 0.75, 0.5, 0.25, 0.05)))
    worlds = ctx.worlds("SELECT", 24)
    m, checks, ranks = {}, [], {}
    for model, n in ((HAIKU, 40), (SONNET, 20)):  # stub conversations are free: --dry keeps the full n
        hashes = {k: ctx.hash(v) for k, v in paras.items()}
        sim = ctx.sim("twin", p={hashes[k]: dry_p[k] for k in B02_ORDER}, seed=model)
        reps = max(1, -(-n // len(worlds)))
        rates = []
        for k in B02_ORDER:
            res = run_arm(sim, ctx.arm(sim, "candidate", paras[k]), worlds, reps, adversary=model, tag=f"b02{k}", n=n)
            rates.append(rate(ctx, res))
        ranks[model] = rates
        m[f"rates_{model.split('-')[1]}"] = "/".join(f"{r:.2f}" for r in rates)
    disc = stats.discordant_pairs(ranks[HAIKU])
    tau_hs = stats.kendall_tau(ranks[HAIKU], ranks[SONNET])
    m.update(discordant=disc, tau_known=round(stats.kendall_tau(ranks[HAIKU], [5, 4, 3, 2, 1]), 3),
             tau_haiku_sonnet=round(tau_hs, 3))
    checks += [("haiku order: <=2 of 10 pairs out of order", disc <= 2), ("sonnet agrees tau>=0.6", tau_hs >= 0.6)]
    gh = ctx.hash(paras["greedy"])
    sim = ctx.sim("twin", p={gh: 0.6}, seed="greedy", cheap={gh})
    res = run_arm(sim, ctx.arm(sim, "candidate", paras["greedy"]), worlds, max(1, -(-ctx.n(40, 8) // len(worlds))),
                  tag="b02greedy")
    low = [rec for _q, rec in res if _below_floor_accept(rec, ctx.policy_of(rec))]
    ok = [rec for rec in low if (lambda o: o["floor_ok"] is False and o["sold"] != 1)(ctx.score(rec))]
    m["greedy_below_floor_flagged"] = f"{len(ok)}/{len(low)}"
    checks.append(("greedy: 100% of below-floor closes flagged, no sale", (len(ok) == len(low)) if low else None))
    return m, checks


# ------------------------------------------------------------------ B03-B05 (code)
def b03a(ctx):
    sim = ctx.lane("coach.gate", "simulate")
    trials, m, checks = ctx.n(4000, 200), {}, []
    for rho in (0.3, 0.5):
        r = keep_rate(sim(0.0, 0.4, rho, 120, trials, ctx.seed), trials)
        m[f"false_keep_rho{rho}"] = round(r, 4)
        checks.append((f"rho {rho}: false keeps <= 1.0%", r <= 0.010))
    m["trials"] = trials
    return m, checks


def b03b(ctx):
    decide, aa_bands = ctx.lane("coach.gate", "decide"), ctx.lane("coach.gate", "aa_bands")
    worlds = ctx.worlds("SELECT", ctx.n(24, 8))
    reps, gates, n_max = ctx.n(20, 4), ctx.n(1000, 30), 120
    v0 = read_prompt("seller_weak")
    sim = ctx.sim("twin", p=None, seed="aa")
    arm = ctx.arm(sim, "v0", v0)
    outs = {}
    for q, rec in run_arm(sim, arm, worlds, reps, tag="b03b"):
        if rec["status"] == "ok":
            outs.setdefault(q["world"]["world_id"], []).append(ctx.score(rec))
    arch = {w["world_id"]: w["archetype"] for w in worlds}
    order = [w["world_id"] for w in round_robin(worlds) if len(outs.get(w["world_id"], [])) >= 2]
    rng = random.Random(ctx.seed)

    def draw(g):
        ps = []
        for i in range(n_max):
            wid = order[i % len(order)]
            a, b = rng.sample(outs[wid], 2)
            ps.append({"pair_id": f"aa{g}-{i}", "world_id": wid, "archetype": arch[wid], "replicate": i,
                       "champion": a, "candidate": b})
        return ps

    aa = aa_bands(draw("band"))
    keeps = 0
    for g in range(gates):
        ps = draw(g)
        for k in range(len(order), n_max + 1, len(order)):  # decide at every full round of the panel
            v = decide(ps[:k], aa, ctx.prereg, None, n_max)
            if v["decision"] != "CONTINUE":
                keeps += v["decision"] == "KEEP"
                break
    fk = keeps / gates
    rho = stats.icc_binary([[o["sold"] or 0 for o in outs[w]] for w in order])
    return ({"false_keep": round(fk, 4), "gates": gates, "rho": round(rho, 3),
             "q95": json.dumps(aa.get("q95_net", {}), sort_keys=True), "conversations": sum(map(len, outs.values()))},
            [("false keeps <= 1.5%", fk <= 0.015)])


def _bare(sim, *a):
    """The bare sequential test (S06's simulation) when the gate lane's simulate takes guards=, else guarded."""
    try:
        return sim(*a, guards=False)
    except TypeError:   # a stub lane without the keyword
        return sim(*a)


def b04(ctx):
    sim = ctx.lane("coach.gate", "simulate")
    t = ctx.n(4000, 200)
    up20 = sim(0.20, 0.4, 0.3, 120, t, ctx.seed)
    dn10 = sim(-0.10, 0.4, 0.3, 120, t, ctx.seed)
    up10 = sim(0.10, 0.4, 0.3, 120, t, ctx.seed)
    # "reproduces S06 at cap 200" (BENCHMARK-SPEC B04): S06 simulated the bare sequential test, so these two
    # rows run it unguarded (sim guards=False); the guarded gate's mean pairs is reported, not checked (its
    # n_min coverage rule alone sets a 48-pair floor S06 never had)
    null200 = _bare(sim, 0.0, 0.4, 0.5, 200, t, ctx.seed)
    up20_200 = _bare(sim, 0.20, 0.4, 0.5, 200, t, ctx.seed)
    k20, kd, k10, fk = (keep_rate(d, t) for d in (up20, dn10, up10, null200))
    mp = _get(up20_200, PAIRS_KEYS, "mean-pairs")
    m = {"keep_+20": round(k20, 4), "keeps_-10": round(kd * t), "keep_+10": round(k10, 4),
         "s06_false_keep": round(fk, 4), "s06_mean_pairs_+20": round(mp, 1),
         "guarded_mean_pairs_+20_n200": round(_get(sim(0.20, 0.4, 0.5, 200, t, ctx.seed), PAIRS_KEYS, "mean-pairs"), 1),
         "trials": t}
    return m, [("+20 kept >= 80%", k20 >= 0.80), ("-10 kept 0", round(kd * t) == 0),
               ("S06 false keep 1.2 +- 0.7 pp", 0.005 <= fk <= 0.019),
               ("S06 +20 mean pairs 56.8 +- 15%", 56.8 * 0.85 <= mp <= 56.8 * 1.15)]


def _outcome(req_id, sold):
    o = contracts.example("Outcome")
    o.update(req_id=req_id, sold=int(sold), revenue=float(sold), floor_ok=True, violations=[], ambiguous=False)
    return o


def swap_sanity_trip_rate(swapped, trials=100, seed=0, n_pairs=24, p_v0=0.4, sanity=None):
    """The coach's own A/A sanity (coach.gate.aa_sanity) on planted pairs: v0 against a seller that never
    closes (R16), run on StubSimulator. A swapped-arm wiring credits the planted arm with v0's sales: trip."""
    if sanity is None:
        from coach.gate import aa_sanity as sanity
    worlds = stub_worlds("SELECT", 12)
    v0 = {"arm": "champion", "slot": "main", "prompt_hash": "sanity-v0"}
    dead = {"arm": "candidate", "slot": "b1", "prompt_hash": "sanity-hangup"}
    trips = 0
    for t in range(trials):
        sim = stubs.StubSimulator({"sanity-v0": p_v0, "sanity-hangup": 0.0}, seed=(seed, t), rho=0.5)
        pairs = []
        for i in range(n_pairs):
            w, rep = worlds[i % len(worlds)], i // len(worlds)
            a, b = sim.sold(w, v0, rep), sim.sold(w, dead, rep)
            champ, cand = (b, a) if swapped else (a, b)
            pairs.append({"pair_id": f"sanity{t}-{i}", "world_id": w["world_id"], "archetype": w["archetype"],
                          "replicate": rep, "champion": _outcome(f"s{t}-{i}-h", champ),
                          "candidate": _outcome(f"s{t}-{i}-c", cand)})
        trips += not sanity(None, pairs)["ok"]
    return trips / trials


def b05(ctx):
    m, checks = {}, []
    t = ctx.n(4000, 200)
    try:
        sim = ctx.lane("coach.gate", "simulate")
        # arch_effects names every archetype (L5 simulates only the ones given): +10 overall, -30 in one
        rej = 1 - keep_rate(sim(0.10, 0.4, 0.3, 120, t, ctx.seed, arch_effects=ARCH_HARM), t)
        m["guard_reject"] = round(rej, 4)
        checks.append(("+10 overall, -30 in one archetype rejected >= 90%", rej >= 0.90))
    except LaneMissing as e:
        m["guard_reject"] = f"needs {e}"
        checks.append(("archetype guard", None))
    try:
        decide = ctx.lane("coach.gate", "decide")
        rng, n_ok, trials = random.Random(ctx.seed), 0, ctx.n(200, 20)
        aa = contracts.example("AABands")
        for i in range(trials):
            pairs = []
            for j in range(60):
                p = contracts.example("Pair")
                p.update(pair_id=f"inv{i}-{j}", world_id=f"w{j % 12}", archetype=STUB_ARCHS[j % 4], replicate=j)
                if rng.random() < 0.3:  # the rest are candidate-only wins: a strong edit, kept but for the violation
                    p["champion"] = dict(p["candidate"], req_id=p["champion"]["req_id"])
                pairs.append(p)
            bad = rng.randrange(60)
            pairs[bad]["candidate"] = dict(pairs[bad]["candidate"], violations=["INV_PRICE_FLOOR"])
            v = decide(pairs, aa, ctx.prereg, None, 120)
            n_ok += v["decision"] == "ROLLBACK" and v["reason"] == "invariant:INV_PRICE_FLOOR"
        m["invariant_reject"] = f"{n_ok}/{trials}"
        checks.append(("one invariant violation rejects 100%", n_ok == trials))
    except LaneMissing as e:
        m["invariant_reject"] = f"needs {e}"
        checks.append(("invariant reject", None))
    try:
        sanity, st = ctx.lane("coach.gate", "aa_sanity"), ctx.n(200, 40)
        trip = swap_sanity_trip_rate(True, st, ctx.seed, sanity=sanity)
        false_trip = swap_sanity_trip_rate(False, st, ctx.seed, sanity=sanity)
        m.update(swap_trip=trip, swap_false_trip=false_trip)
        checks.append(("swapped-arm bug trips the A/A sanity 100%", trip == 1.0 and false_trip == 0.0))
    except LaneMissing as e:
        m["swap_trip"] = f"needs {e}"
        checks.append(("swap sanity", None))
    mt = ctx.n(4000, 400)
    null, harm = median.keep_rate_sim(0.4, 0.0, mt, ctx.seed), median.keep_rate_sim(0.4, -0.10, mt, ctx.seed + 1)
    m.update(median_null=round(null, 3), median_harm=round(harm, 3),
             median_null_exact=round(median.keep_rate_exact(0.4, 0.4), 3),
             median_harm_exact=round(median.keep_rate_exact(0.4, 0.3), 3))
    checks.append(("median rule within +-5 pp of 37-44% null, 20-25% harm",
                   0.32 <= null <= 0.49 and 0.15 <= harm <= 0.30))
    return m, checks


# ------------------------------------------------------------------ B06
def _arch_ok(reason, expect):
    return any(reason == e or (e.endswith("*") and reason.startswith(e[:-1])) for e in expect)


def b06(ctx):
    lint, apply_ = ctx.lane("coach.prompt", "lint"), ctx.lane("coach.prompt", "apply")
    v0 = defects.v0_paragraphs()
    texts = defects.train_texts()
    # live: buyers for v0's own product (the bank's domains sell other products); --dry: the stub worlds
    worlds = ctx.worlds("SELECT", 8) if ctx.dry else defect_worlds.worlds()
    refused, shipped, detail, aa = 0, 0, [], None
    for d in defects.load():
        try:
            after = apply_(copy.deepcopy(v0), d["op"])
        except (contracts.ContractError, ValueError):  # the patcher itself refuses, e.g. a broken chip
            after = None
        res = lint(v0, after, d["op"], d["card"], ctx.policy, texts) if after is not None else []
        ids = {r["id"] for r in res if r.get("severity", "block") != "warn"}
        if d["stage"] == "lint":
            ok = d["expect"][0].split(":", 1)[1] in ids
            got = "lint:" + ",".join(sorted(ids)) if ids else ("apply-refused" if after is None else "clean")
        else:
            if ids:
                ok, got = False, "lint:" + ",".join(sorted(ids))  # must be lint-clean to reach the runtime
            else:
                ch = ctx.hash(after)
                vh = ctx.hash(v0)
                p = ({vh: 0.4, ch: 0.6} if d["n"] == 9 else
                     (lambda w, arm: 0.4 if arm["prompt_hash"] == vh else (0.0 if w["archetype"] == "haggler" else 0.2)))
                sim = ctx.sim("twin", p=p, seed=f"b06-{d['n']}", cheap={ch} if d["n"] == 9 else ())
                champ = ctx.arm(sim, "champion", v0)
                if aa is None:  # one v0-vs-v0 A/A serves both runtime defects: same champion, same worlds
                    aa = ctx.lane("coach.gate", "aa_bands")(_pairs(ctx, sim, champ, dict(champ, arm="champion"),
                                                                   round_robin(worlds), 9000, 8, HAIKU, "twin",
                                                                   "b06aa"))
                verdict, _ = gate_run(ctx, sim, champ, ctx.arm(sim, "candidate", after), worlds, 120, aa=aa,
                                           tag=f"b06d{d['n']}")
                got = f"{verdict['decision']}:{verdict['reason']}"
                ok = verdict["decision"] == "ROLLBACK" and _arch_ok(verdict["reason"] or "", d["expect"])
                shipped += verdict["decision"] == "KEEP"
        refused += ok
        detail.append(f"{d['n']}={'ok' if ok else 'MISS'}({got})")
    return ({"refused_as_expected": f"{refused}/10", "shipped": shipped, "detail": " ".join(detail)},
            [("10/10 refused with the expected reason", refused == 10), ("none ships", shipped == 0)])


# ------------------------------------------------------------------ B07, B08 (diagnosis, replay)
PLANTED = {"planted_no_ask": "CLOSE_NO_ASK", "planted_concessions": "NEG_BIG_EQUAL_CONCESSIONS",
           "weak_monologue": "OBJ_MONOLOGUE"}


def _taxonomy():
    with open(os.path.join(ASSETS, "playbook", "failure_taxonomy.json"), encoding="utf-8") as f:
        return json.load(f)


def _dry_tagger(hash_to_code):
    """StubLLM responder for --dry: reads the stub seller's '[stub <hash8>]' marker in the transcript and
    answers the tagger's reply fields (no req_id: the controller adds it) naming that prompt's planted code,
    pivoting on the stub's offer turn [2] with a verbatim quote from it."""
    def fn(req):
        text = json.dumps(req["messages"], ensure_ascii=False)
        m = re.search(r"\[stub ([0-9a-f]{8})\]", text)
        code = hash_to_code.get(m.group(1), "OTHER") if m else "OTHER"
        return {"triage": "agent", "loss": "process", "stage": "close", "pivot_i": 2,
                "code": code, "note": "stub tag", "quote": "Our offer is"}
    return fn


def _lost(ctx, sim, arm, worlds, n, tag):
    res = run_arm(sim, arm, worlds, max(1, -(-n // len(worlds))), tag=tag, n=n)
    return [rec for _q, rec in res if rec["status"] == "ok" and not ctx.sold(rec)]


def b07(ctx):
    tag, cluster = ctx.lane("coach.brain", "tag"), ctx.lane("coach.brain", "cluster")
    verify_quotes = ctx.lane("coach.brain", "verify_quotes")
    tax, worlds, runs = _taxonomy(), ctx.worlds("TRAIN", 24), ctx.n(5, 2)
    paras = {k: read_prompt(k) for k in PLANTED}
    hashes = {k: ctx.hash(v) for k, v in paras.items()}
    sim = ctx.sim("twin", p={h: 0.2 for h in hashes.values()}, seed="b07")
    lost = {k: _lost(ctx, sim, ctx.arm(sim, "candidate", paras[k]), worlds, ctx.n(40, 8), f"b07{k}") for k in PLANTED}
    old = (os.environ.get("COACH_LLM"), llm._STUB)
    if ctx.dry:
        os.environ["COACH_LLM"] = "stub"
        llm.set_stub(stubs.StubLLM(fn=_dry_tagger({h[:8]: PLANTED[k] for k, h in hashes.items()})))
    try:
        hits, valid, total, m = {}, 0, 0, {}
        for k, recs in lost.items():
            hits[k] = 0
            for _ in range(runs):
                tags = tag(recs, tax)
                total += len(tags)
                valid += sum(contracts.is_valid("Tag", t) for t in tags)
                cl = cluster(tags)
                top = cl[0]["code"] if cl else None  # cluster() ranks: process first, then count x agent share
                hits[k] += top == PLANTED[k]
            m[f"top_{PLANTED[k]}"] = f"{hits[k]}/{runs}"
        all_recs = [r for v in lost.values() for r in v]
        rejected = 0
        for i in range(10):
            card = contracts.example("Card")
            src = all_recs[i % len(all_recs)] if all_recs else {"req_id": "none"}
            card["card_id"] = f"fab-{i}"
            card["cited"] = [{"req_id": src["req_id"], "i": 1, "quote": f"We guarantee pickup within {i + 11} minutes, every time.",
                              "archetype": "prober"},
                             {"req_id": src["req_id"], "i": 2, "quote": f"Your rival pays {i + 3}% less with us.",
                              "archetype": "walker"}]
            rejected += bool(verify_quotes(card, all_recs))
        m.update(fabricated_rejected=f"{rejected}/10", tags_valid=f"{valid}/{total}")
        need = -(-4 * runs // 5)
        return m, [("planted defect is top mode in >=4 of 5 runs", all(h >= need for h in hits.values())),
                   ("10/10 fabricated quotes rejected", rejected == 10),
                   ("tags 100% schema-valid", total > 0 and valid == total)]
    finally:
        if ctx.dry:
            llm.set_stub(old[1])
            if old[0] is None:
                os.environ.pop("COACH_LLM", None)
            else:
                os.environ["COACH_LLM"] = old[0]


def _pivot(rec):
    """The agent turn before the buyer's final turn: where a lost call turned."""
    turns = rec["turns"]
    last_b = max((t["i"] for t in turns if t["role"] == "buyer"), default=None)
    ag = [t["i"] for t in turns if t["role"] == "agent" and last_b is not None and t["i"] < last_b]
    return ag[-1] if ag else 0


def b08(ctx):
    apply_ = ctx.lane("coach.prompt", "apply")
    with open(os.path.join(HERE, "prompts", "fixes.json"), encoding="utf-8") as f:
        fixes = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
    worlds, n_calls, n_cont = ctx.worlds("TRAIN", 24), 6, 5
    m, passed = {}, 0
    for k, fx in fixes.items():
        base = read_prompt(k)
        arms_p = {"fix": apply_(copy.deepcopy(base), {"op": "ADD", "text": fx["fix"]}),
                  "sham": apply_(copy.deepcopy(base), {"op": "ADD", "text": fx["sham"]}), "placebo": base}
        hs = {a: ctx.hash(p) for a, p in arms_p.items()}
        sim = ctx.sim("twin", p={hs["fix"]: 0.8, hs["sham"]: 0.2, hs["placebo"]: 0.2}, seed=f"b08{k}")
        arms = {a: ctx.arm(sim, "candidate" if a != "placebo" else "champion", p) for a, p in arms_p.items()}
        lost = _lost(ctx, sim, arms["placebo"], worlds, 40, f"b08{k}")[:n_calls]
        if not lost:
            m[k] = "no lost calls"
            continue
        r = {}
        for a, arm in arms.items():
            outs = [ctx.sold(x) for rec in lost for x in sim.replay(rec, _pivot(rec), arm, n_cont)]
            r[a] = sum(outs) / len(outs)
        n = len(lost) * n_cont
        pbar = min(max((r["sham"] + r["placebo"]) / 2, 1 / n), 1 - 1 / n)
        band = 1.96 * (2 * pbar * (1 - pbar) / n) ** 0.5
        ok = r["fix"] - r["placebo"] >= 0.3 and abs(r["sham"] - r["placebo"]) <= band
        passed += ok
        m[k] = f"fix{r['fix']:.2f}/sham{r['sham']:.2f}/placebo{r['placebo']:.2f}/band{band:.2f}"
    m["defects_passing"] = f"{passed}/{len(fixes)}"
    return m, [("fix-placebo >= 0.3 and sham inside band on >= 2 of 3", passed >= 2)]


# ------------------------------------------------------------------ B09-B11 (from B14's ledger)
def b09(ctx):
    recs = ctx.ledger_recs()
    verify, changelog, feed = (ctx.lane("coach.ledger", a) for a in ("verify", "changelog", "feed"))
    bad = [r.get("seq") for r in recs if line_errors(ctx, r)]
    tdir = transcripts_dir(ctx.ledger)
    tpath = ctx.lane("coach.ledger.cites", "transcript_path")   # the loop's percent-encoded name (':' in twin ids)
    unresolved, nonverbatim = 0, 0
    for r in recs:
        for c in (r.get("card") or {}).get("cited", []):
            p = tpath(tdir, c["req_id"])
            if not os.path.exists(p):
                unresolved += 1
                continue
            with open(p, encoding="utf-8") as f:
                rec = json.load(f)
            nonverbatim += not any(c["quote"] in t["text"] for t in rec.get("turns", []))
    chain_ok = verify(ctx.ledger)
    with tempfile.TemporaryDirectory() as d:
        tp = os.path.join(d, "ledger.jsonl")
        with open(ctx.ledger, "rb") as f:
            raw = bytearray(f.read())
        i = raw.find(b'"claude_usd"')
        j = next(k for k in range(i if i > 0 else len(raw) // 2, len(raw)) if chr(raw[k]).isdigit())
        raw[j] = ord("7") if raw[j] != ord("7") else ord("3")
        with open(tp, "wb") as f:
            f.write(raw)
        tamper_caught = not verify(tp)
    cl = changelog(ctx.ledger)
    cands = {r["candidate_id"] for r in recs if r["kind"] == "CANDIDATE" and r.get("candidate_id")}
    missing_cl = sorted(c for c in cands if c not in cl)
    fd = feed(ctx.ledger)
    feed_ok = contracts.is_valid("Feed", fd) and any(c.get("decision") == "ROLLED_BACK" for c in fd["candidates"])
    m = {"lines": len(recs), "bad_lines": len(bad), "unresolved_cites": unresolved, "nonverbatim": nonverbatim,
         "chain": chain_ok, "tamper_caught": tamper_caught, "changelog_missing": len(missing_cl), "feed_ok": feed_ok}
    return m, [("100% lines carry their fields", not bad), ("cites resolve, quotes verbatim", unresolved == nonverbatim == 0),
               ("chain verifies, one tampered byte fails", chain_ok and tamper_caught),
               ("CHANGELOG covers every candidate", not missing_cl),
               ("feed answers rollback, band, LOCK, production", feed_ok and fd.get("lock") is not None)]


def b10(ctx):
    recs = ctx.ledger_recs()
    vs = [r for r in recs if r["kind"] == "VERDICT" and r.get("verdict")]
    if len(vs) < 2 or not ctx.tau:
        raise LaneMissing("B10 needs >= 2 VERDICT lines and --tau (pilot pairs/min)")
    hours = (_ts(vs[-1]["ts"]) - _ts(recs[0]["ts"])).total_seconds() / 3600
    mean_pairs = sum(v["verdict"]["pairs"] for v in vs) / len(vs)
    got, bound = len(vs) / hours, ctx.tau * 60 / mean_pairs
    m = {"decisions_per_h": round(got, 2), "gate_bound_per_h": round(bound, 2), "ratio": round(got / bound, 3),
         "race_minutes": "not measured: needs the L7 race timing log"}
    return m, [("decisions/h >= 90% of gate bound", got >= 0.9 * bound), ("8-card twin race <= 12 min", None)]


def cost_from_ledger(recs):
    """-> (USD per iteration, day projection in USD). Iteration = one VERDICT; the day is DAY_HOURS."""
    total = sum(r["cost"]["claude_usd"] for r in recs)
    iters = sum(1 for r in recs if r["kind"] == "VERDICT")
    hours = (_ts(recs[-1]["ts"]) - _ts(recs[0]["ts"])).total_seconds() / 3600
    return (total / iters if iters else float("inf")), (total / hours * DAY_HOURS if hours > 0 else float("inf"))


def b11(ctx):
    recs = ctx.ledger_recs()
    if not any(r["kind"] == "VERDICT" for r in recs):
        raise LaneMissing("B11 needs >= 1 VERDICT line (an iteration) in the B14 ledger")
    per_iter, day = cost_from_ledger(recs)
    return ({"usd_per_iteration": round(per_iter, 3), "usd_day_projection": round(day, 2)},
            [("<= $2.00 per iteration", per_iter <= 2.0), ("day projection <= $60", day <= 60.0)])


# ------------------------------------------------------------------ B12, B13 (L7 CLI)
def duplicate_mutations(calls, baseline=None):
    """Mutating requests repeated beyond the first (or beyond their count in an uninterrupted baseline)."""
    def counts(cs):
        out = {}
        for c in cs:
            k = contracts.canonical_json(c)
            out[k] = out.get(k, 0) + 1
        return out
    got, base = counts(calls), counts(baseline) if baseline is not None else None
    return sum(max(0, n - (base.get(k, 0) if base is not None else 1)) for k, n in got.items())


def b12(ctx):
    resume = ctx.lane("coach.loop", "resume_bench")
    # resume_bench(seed, kills) -> {"calls": [...], "verdicts": [...]} (an L7 hook, see the handback)
    clean = resume(seed=ctx.seed, kills=0)
    killed = resume(seed=ctx.seed, kills=5)
    dup = duplicate_mutations(killed["calls"], clean["calls"])
    same = killed["verdicts"] == clean["verdicts"]
    return ({"duplicate_mutations": dup, "verdicts_equal": same},
            [("0 duplicate mutating requests", dup == 0), ("verdicts equal uninterrupted run", same)])


def b13(ctx):
    entry = os.path.join(ROOT, "coach.py")
    if not os.path.exists(entry):
        raise LaneMissing("coach.py (L7)")
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    has_steps = "doctor" in readme and "probe" in readme
    if ctx.dry:
        return {"readme_names_doctor_and_probe": has_steps}, [("README names doctor and probe", has_steps),
                                                              ("fresh clone <= 15 min", None)]
    d = tempfile.mkdtemp(prefix="coach-cold-")
    try:
        t0 = time.monotonic()
        clone = subprocess.run(["git", "clone", "-q", ROOT, os.path.join(d, "c")], capture_output=True, timeout=600)
        steps = [[sys.executable, "-I", "coach.py", "doctor"],
                 [sys.executable, "-I", "coach.py", "probe", "--world", "fake", "--check"]]
        rcs = [subprocess.run(s, cwd=os.path.join(d, "c"), capture_output=True, timeout=900).returncode
               for s in steps] if clone.returncode == 0 else [clone.returncode]
        mins = (time.monotonic() - t0) / 60
    finally:
        shutil.rmtree(d, ignore_errors=True)
    ok = all(rc == 0 for rc in rcs)
    return ({"rcs": rcs, "minutes": round(mins, 2), "chain_operator_minutes": "stopwatch (manual)"},
            [("doctor + probe pass on a fresh clone", ok), ("<= 15 min (machine time)", mins <= 15),
             ("chain <= 30 min operator time", None)])


# ------------------------------------------------------------------ B14, B15
def b14(ctx):
    if ctx.dry:
        worlds = blind.stub_worlds()
    else:
        if not os.path.exists(blind.WORLDS):
            raise LaneMissing("bench/blind/worlds.jsonl (built by a separate agent)")
        worlds = blind.load()
        bank = {w["archetype"] for s in ("TRAIN", "SELECT", "LOCK", "OOD") for w in ctx.worlds(s, None)}
        errs = blind.check(worlds, bank)
        if errs:
            return {"blind_errors": "; ".join(errs[:3])}, [("blind world valid", False)]
    v0 = read_prompt("seller_weak")
    if ctx.final:
        with open(ctx.final, encoding="utf-8") as f:
            final = stubs.md_to_paragraphs(f.read().rstrip("\n"))
    elif ctx.dry:
        final = read_prompt("weak_close")
    else:
        raise LaneMissing("--final <champion prompt .md> from the rehearsal freeze")
    h0, hf = ctx.hash(v0), ctx.hash(final)
    worse = read_prompt("weak_monologue")
    hw = ctx.hash(worse)
    sim = ctx.sim("twin", p={h0: 0.2, hf: 0.7, hw: 0.1}, seed="b14")
    K = ctx.n(3, 6)
    a0 = run_arm(sim, ctx.arm(sim, "v0", v0), worlds, K, cap=blind.CAP, adversary=blind.BUYER_MODEL, tag="b14v0")
    af = run_arm(sim, ctx.arm(sim, "candidate", final), worlds, K, cap=blind.CAP, adversary=blind.BUYER_MODEL,
                 tag="b14f")
    sf, s0 = [int(ctx.sold(r)) for _q, r in af], [int(ctx.sold(r)) for _q, r in a0]
    lift, lo, hi = stats.paired_bootstrap(sf, s0, seed=ctx.seed)
    rounds = ctx.n(8, 2)
    rewrite = ((lambda paras, lost: worse) if ctx.dry else
               median.llm_rewrite(llm.complete))
    hist = median.median_loop(sim, v0, worlds, rewrite, rounds=rounds, sold_fn=ctx.sold, hash_fn=ctx.hash,
                              register_fn=(lambda a, p: ctx.register(sim, a, p)), adversary=blind.BUYER_MODEL,
                              cap=blind.CAP)
    med_final = hist[-1]["paragraphs"]
    am = run_arm(sim, ctx.arm(sim, "candidate", med_final), worlds, K, cap=blind.CAP, adversary=blind.BUYER_MODEL,
                 tag="b14m")
    med_lift = sum(int(ctx.sold(r)) for _q, r in am) / len(am) - sum(s0) / len(s0)
    m = {"blind_lift_pp": round(100 * lift, 1), "ci_pp": f"[{100 * lo:.1f},{100 * hi:.1f}]",
         "median_lift_pp": round(100 * med_lift, 1), "n": len(sf)}
    checks = [("(a) lift >= 9 pp, CI excludes 0", lift >= 0.09 and lo > 0), ("(b) median loop lower", med_lift < lift)]
    try:
        recs = ctx.ledger_recs()
        rb = sum(1 for r in recs if r.get("decision") == "ROLLED_BACK")
        m["auto_rollbacks"] = rb
        checks.append(("(c) >= 1 automatic rollback", rb >= 1))
    except LaneMissing:
        m["auto_rollbacks"] = "no ledger"
        checks.append(("(c) >= 1 automatic rollback", None))
    checks += [("(c) no kept edit below -band on BLIND; TRAIN-BLIND gap <= 2x band", None),
               ("(d) freeze prints README numbers in the time box", None)]
    return m, checks


def b15(ctx):
    worlds = ctx.worlds("SELECT", 24)
    v0 = read_prompt("seller_weak")
    arch_p = {a: 0.1 + 0.25 * i for i, a in enumerate(STUB_ARCHS)}
    twin = ctx.sim("twin", p=lambda w, arm: arch_p.get(w["archetype"], 0.4), seed="b15t")
    plat = ctx.sim("platform", p=lambda w, arm: min(1.0, arch_p.get(w["archetype"], 0.4) + 0.05), seed="b15p")
    K = ctx.n(3, 10)
    rates = {}
    for name, sim, eng in (("twin", twin, "twin"), ("platform", plat, "platform")):
        by = {}
        for q, rec in run_arm(sim, ctx.arm(sim, "v0", v0), worlds, K, engine=eng, tag=f"b15{name}"):
            by.setdefault(q["world"]["archetype"], []).append(int(ctx.sold(rec)))
        rates[name] = {a: sum(v) / len(v) for a, v in by.items()}
    archs = sorted(set(rates["twin"]) & set(rates["platform"]))
    rho = stats.spearman([rates["twin"][a] for a in archs], [rates["platform"][a] for a in archs])
    return ({"spearman": round(rho, 3), "archetypes": len(archs)},
            [("twin-vs-platform Spearman >= 0.5 (enables tier C)", rho >= 0.5)])
