"""The round composer: Ports.prepare (STRATEGY §4 Round, steps 1-6).

    prepare(champion, ctx) -> {finalists, rejected, screen, lint, cost_usd, proposer, train}

1. TRAIN: the champion once per TRAIN world (K=1), caps and adversary models cycled, on the gate's engine;
   kept per champion prompt, so it re-runs only after a KEEP or an empty round (ctx train_epoch); records
   already in the transcript store (an earlier process) are reused, never re-run.
2. Score; tag the lost calls (Haiku); drop simulator faults and unwinnables; cluster (code) into modes.
3. Propose up to 8 cards over the modes (Opus, high effort); round 1 before any KEEP may RESTRUCTURE.
4. Quotes verified verbatim, then L2 lint; a blocking lint item rejects (an `authority` item is PROPOSED_ONLY).
5. Twin race: Sequential Halving over the top RACE_SIZE lint-clean cards against a placebo (the champion
   itself) on the lost TRAIN worlds, every arm of a stage in one twin batch; finalists come back in race order,
   winner first.
6. Platform screen: not run here (no custom-eval panel on the fake); `screen` carries the twin race.
The proposer's digest also carries, when present: `retry` (the lint messages of the last round without a
finalist, REVIEW-FINDINGS #37), `double_down` (the last KEEP's lever, AI-ALPHA 2) and `contrast` (per loss
mode and archetype, the lost call's pivot turn beside the seller line of a won TRAIN call of the same archetype,
AI-ALPHA 1; skipped where no call of that archetype was won). lint_bundle(champion, card) lints a bundle.
The lanes come in as functions (wiring.build_env), so tests run it on stubs.
"""
import copy
import json
import os

from .. import contracts
from . import planner

N_CARDS = 8          # STRATEGY §4 Round step 3: 8 cards
MIN_MODES = 3        # STRATEGY §4 Round step 3: across at least 3 modes (the proposer enforces it)
RACE_SIZE = 4        # STRATEGY §4 Round step 5: Sequential Halving 4 -> 2 -> 1
DROP_TRIAGE = ("simulator", "unwinnable")   # STRATEGY §4 Round step 2 (S10)
CONTRAST_ARCHS = 2   # AI-ALPHA 1: per mode, won lines for 2 archetypes (a card cites >= 2 archetypes)
QUOTE_CHARS = 240    # a contrast quote is one seller turn, clipped
MAX_HINTS = 10       # team8-live roles/CAPTAIN.md: at most 10 hints
FINDING_CHARS = 200  # roles/CAPTAIN.md: finding <= 200 chars
HINTS_DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))), "team8-live", "rounds", "hints.json")   # the kit beside the coach clone


def won_line(rec):
    """(i, text) of a won call's decisive seller line: the last agent turn before the buyer's last turn."""
    turns = rec.get("turns") or []
    last_buyer = max((k for k, t in enumerate(turns) if t["role"] == "buyer"), default=None)
    if last_buyer is None:
        return None
    agent = [t for t in turns[:last_buyer] if t["role"] == "agent" and (t.get("text") or "").strip()]
    return (agent[-1]["i"], agent[-1]["text"]) if agent else None


def round_robin(worlds):
    by = {}
    for w in worlds:
        by.setdefault(w["archetype"], []).append(w)
    lists, out = [list(by[a]) for a in sorted(by)], []
    while any(lists):
        for lst in lists:
            if lst:
                out.append(lst.pop(0))
    return out


def hints_path():
    return os.environ.get("COACH_HINTS") or HINTS_DEFAULT


def load_hints(path, champions):
    """Teammates' findings (team8-live rounds/hints.json, GAPS gap 5) for the proposer's digest: rows
    {pkt, mode, finding <= FINDING_CHARS, req_ids (TRAIN only), champion in `champions`}, first MAX_HINTS kept.
    A missing or unreadable file, or any other row, gives nothing: hints inform, never block a round."""
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for h in rows if isinstance(rows, list) else []:
        if not (isinstance(h, dict) and all(isinstance(h.get(k), str) and h[k] for k in ("pkt", "mode", "finding"))
                and len(h["finding"]) <= FINDING_CHARS and h.get("champion") in champions
                and isinstance(h.get("req_ids"), list) and h["req_ids"]
                and all(isinstance(r, str) and r.startswith("train-") for r in h["req_ids"])):
            continue
        out.append({k: h[k] for k in ("pkt", "mode", "finding", "req_ids", "champion")})
        if len(out) >= MAX_HINTS:
            break
    return out


class Composer:
    def __init__(self, *, train_sim, twin, score, worlds, prereg, policy, apply, prompt_hash, to_md, lint,
                 tag, cluster, propose, verify_quotes, make_windows, taxonomy, base_snapshot,
                 register_prompt=None, llm_for=None, proposer_label=None, model_backend=True, race_size=RACE_SIZE):
        self.train_sim, self.twin, self.score = train_sim, twin, score
        self.worlds, self.prereg, self.policy = worlds, prereg, policy
        self.apply, self.prompt_hash, self.to_md, self.lint = apply, prompt_hash, to_md, lint
        self.tag, self.cluster, self.propose = tag, cluster, propose
        self.verify_quotes, self.make_windows, self.taxonomy = verify_quotes, make_windows, taxonomy
        self.base = base_snapshot
        self.register_prompt = register_prompt or (lambda ph, p: None)
        self.llm_for = llm_for or (lambda step, data: None)
        self.proposer_label = proposer_label
        self.model_backend, self.race_size = model_backend, race_size
        self._train, self.log = {}, []
        self._last = None     # (champion prompt hash, TRAIN records) of the last round, for lint_bundle

    # ------------------------------------------------------------ helpers
    def snapshot(self, champion):
        p = champion["paragraphs"]
        return contracts.validate("Snapshot", {
            "slot": champion["slot"], "paragraphs": copy.deepcopy(p), "prompt_md": self.to_md(p),
            "initial_message": self.base.get("initial_message"), "model": self.base.get("model") or "",
            "counters": {}, "prompt_hash": self.prompt_hash(p)})

    def _arm(self, role, paragraphs, slot):
        ph = self.prompt_hash(paragraphs)
        self.register_prompt(ph, paragraphs)
        return {"arm": role, "slot": slot, "prompt_hash": ph}

    def _reqs(self, tag, arm, worlds, engine, replicate=0):
        caps, advs = self.prereg["caps"], self.prereg["adversary_models"]
        out = []
        for i, w in enumerate(worlds):
            rid = f"{tag}:{w['world_id']}:{replicate}:{arm['prompt_hash'][:12]}"
            out.append({"req_id": rid, "pair_id": rid, "arm": dict(arm), "world": w,
                        "cap": caps[i % len(caps)], "adversary_model": advs[(i // len(caps)) % len(advs)],
                        "replicate": replicate, "engine": engine})
        return out

    def _run(self, sim, reqs):
        got = {}
        sim.run(reqs, lambda rec: got.__setitem__(rec["req_id"], rec))
        return [got[r["req_id"]] for r in reqs if r["req_id"] in got]

    def _run_groups(self, sim, groups):
        """{gid: reqs} in ONE simulator batch (N11: every race arm and the placebo at the twin's full width, no
        barrier per arm), interleaved world by world so a halted stage leaves every arm equally far; a req id
        two groups share (two cards with one prompt) runs once. -> {gid: records in that group's order}."""
        order, seen = [], set()
        for i in range(max((len(v) for v in groups.values()), default=0)):
            for reqs in groups.values():
                if i < len(reqs) and reqs[i]["req_id"] not in seen:
                    seen.add(reqs[i]["req_id"])
                    order.append(reqs[i])
        got = {r["req_id"]: r for r in self._run(sim, order)}
        return {g: [got[r["req_id"]] for r in reqs if r["req_id"] in got] for g, reqs in groups.items()}

    def _stored(self, reqs):
        """TRAIN records already in the train engine's transcript store (a resumed process): reused, never
        re-run, so a resume starts no duplicate run and the transcripts that cards cite stay as quoted."""
        store = getattr(self.train_sim, "store", None)
        if store is None:
            return {}
        from . import transcripts
        out = {}
        for q in reqs:
            try:
                rec = transcripts.read(store.dir, q["req_id"])
            except (OSError, ValueError):
                continue
            if rec.get("req_id") == q["req_id"]:
                out[q["req_id"]] = rec
        return out

    def train(self, champion, epoch=0):
        """TRAIN at K=1 on the gate's engine: (records, {req_id: world}), cached per champion prompt and epoch.
        An epoch above 0 (ctx train_epoch, after an empty round) re-reads TRAIN as replicate `epoch`."""
        ph = self.prompt_hash(champion["paragraphs"])
        key = (ph, int(epoch))
        if key not in self._train:
            ws = round_robin(self.worlds.get("TRAIN") or [])
            arm = self._arm("champion", champion["paragraphs"], champion["slot"])
            engine = "twin" if self.train_sim.name == "twin" else "platform"
            reqs = self._reqs(f"train-{ph[:8]}", arm, ws, engine, replicate=int(epoch))
            have = self._stored(reqs)
            recs = {r["req_id"]: r for r in self._run(self.train_sim, [q for q in reqs if q["req_id"] not in have])}
            recs.update(have)
            self._train[key] = ([recs[q["req_id"]] for q in reqs if q["req_id"] in recs],
                                {r["req_id"]: r["world"] for r in reqs})
        return self._train[key]

    def contrast(self, recs, tags, arch, modes):
        """AI-ALPHA 1: per mode, up to CONTRAST_ARCHS archetypes with a lost call (its tag's pivot quote) and a
        won TRAIN call of the same archetype (its decisive seller line). No win of that archetype: skipped."""
        won = {}
        for r in sorted((r for r in recs if r["status"] == "ok" and self.score(r)["sold"] == 1),
                        key=lambda r: r["req_id"]):
            line = won_line(r)
            if line:
                won.setdefault(arch.get(r["req_id"]), []).append((r["req_id"], line))
        by_req = {t["req_id"]: t for t in tags}
        out = []
        for m in modes:
            seen = set()
            for rid in sorted(m.get("req_ids") or []):
                a, t = arch.get(rid), by_req.get(rid)
                if t is None or a in seen or not won.get(a) or len(seen) >= CONTRAST_ARCHS:
                    continue
                seen.add(a)
                wid, (wi, wtext) = won[a][0]
                out.append({"mode": m["code"], "archetype": a,
                            "lost": {"req_id": rid, "i": t.get("pivot_i"),
                                     "quote": str(t.get("quote", ""))[:QUOTE_CHARS]},
                            "won": {"req_id": wid, "i": wi, "quote": wtext[:QUOTE_CHARS]}})
        return out

    def lint_bundle(self, champion, card):
        """L2 lint on a composed bundle against the champion, with the round's TRAIN texts and records
        (REVIEW-FINDINGS #38)."""
        ph = self.prompt_hash(champion["paragraphs"])
        recs = self._last[1] if self._last and self._last[0] == ph else self.train(champion)[0]
        texts = [t["text"] for r in recs for t in r["turns"] if t["role"] == "buyer"]
        after = self.apply(champion["paragraphs"], card["op"])
        return list(self.lint(champion["paragraphs"], after, card["op"], card, self.policy, texts, records=recs))

    # ------------------------------------------------------------ twin race
    def _sold_rate(self, recs):
        out = [self.score(r) for r in recs if r["status"] == "ok"]
        return (sum(1 for o in out if o["sold"] == 1) / len(out)) if out else 0.0, len(out)

    def race(self, champion, cards, lost_worlds, key):
        """Sequential Halving on the twin: each stage runs every surviving arm and the placebo on the lost worlds
        (one more replicate per stage) as one batch, then keeps the better half. -> (ordered cards, {card_id: {twin: {repair, placebo, n}}})"""
        if not cards or not lost_worlds:
            return list(cards), {}
        placebo = self._arm("champion", champion["paragraphs"], "twin")
        arms = {c["card_id"]: self._arm("candidate", self.apply(champion["paragraphs"], c["op"]), "twin")
                for c in cards}
        score, alive, stage, plac = {c["card_id"]: [] for c in cards}, [c["card_id"] for c in cards], 0, []
        won = lambda recs: [1 if self.score(r)["sold"] == 1 else 0 for r in recs if r["status"] == "ok"]  # noqa: E731
        while True:
            groups = {cid: self._reqs(f"{key}-race-s{stage}", arms[cid], lost_worlds, "twin", stage) for cid in alive}
            groups[None] = self._reqs(f"{key}-placebo-s{stage}", placebo, lost_worlds, "twin", stage)
            got = self._run_groups(self.twin, groups)
            for cid in alive:
                score[cid] += won(got[cid])
            plac += won(got[None])
            if len(alive) <= 1:
                break
            order = {c["card_id"]: i for i, c in enumerate(cards)}
            alive = sorted(alive, key=lambda c: (-(sum(score[c]) / max(1, len(score[c]))), order[c]))
            alive = alive[:max(1, len(alive) // 2)]
            stage += 1
        rate = lambda xs: round(sum(xs) / len(xs), 4) if xs else 0.0  # noqa: E731
        p_rate = rate(plac)
        screen = {cid: {"twin": {"repair": rate(score[cid]), "placebo": p_rate, "n": len(score[cid])}}
                  for cid in score}
        order = {c["card_id"]: i for i, c in enumerate(cards)}
        ranked = sorted(cards, key=lambda c: (-len(score[c["card_id"]]), -rate(score[c["card_id"]]),
                                              order[c["card_id"]]))
        return ranked, screen

    # ------------------------------------------------------------ the round
    def __call__(self, champion, ctx):
        recs, world_of = self.train(champion, ctx.get("train_epoch", 0))
        self._last = (self.prompt_hash(champion["paragraphs"]), recs)
        arch = {rid: w["archetype"] for rid, w in world_of.items()}
        ok = [r for r in recs if r["status"] == "ok"]
        lost = [r for r in ok if self.score(r)["sold"] != 1]
        by_id = {r["req_id"]: r for r in lost}
        tags = self.tag(lost, self.taxonomy, llm_fn=self.llm_for("tag", by_id), log=self.log) if lost else []
        agent_tags = [t for t in tags if t["triage"] not in DROP_TRIAGE]
        modes = [m for m in self.cluster(agent_tags, arch) if m["code"] not in ctx.get("skip_modes", [])]
        windows = self.make_windows(lost, agent_tags, arch)
        windows = [w for w in windows if w["mode"] in {m["code"] for m in modes}]
        digest = {"round": ctx["round"], "train_calls": len(ok), "lost": len(lost), "tags": len(tags),
                  "dropped_triage": len(tags) - len(agent_tags), "modes": [m["code"] for m in modes]}
        for k in ("retry", "double_down"):
            if ctx.get(k):
                digest[k] = ctx[k]
        hints = load_hints(hints_path(), {champion.get("id"), self.prompt_hash(champion["paragraphs"])} - {None})
        if hints:
            digest["hints"] = hints
        con = self.contrast(ok, agent_tags, arch, modes) if modes else []
        if con:
            digest["contrast"] = con
        cards = []
        if modes and windows:
            snap = self.snapshot(champion)
            cards = self.propose(snap, modes, windows, digest, n=N_CARDS,
                                 llm_fn=self.llm_for("propose", {"modes": modes, "windows": windows, "n": N_CARDS}),
                                 facts=self.policy.get("fact_sheet"),
                                 allow_restructure=ctx["round"] == 1 and ctx.get("keeps", 0) == 0,
                                 log=self.log, archetype_of=arch)
        buyer_texts = [t["text"] for r in recs for t in r["turns"] if t["role"] == "buyer"]
        finalists, rejected, lints = [], [], {}
        for c in cards:
            q = self.verify_quotes(c, recs, arch)
            after = self.apply(champion["paragraphs"], c["op"])
            res = list(self.lint(champion["paragraphs"], after, c["op"], c, self.policy, buyer_texts, records=recs))
            res += [{"id": "evidence", "severity": "block", "msg": e} for e in q]
            lints[c["card_id"]] = res
            blocks = [x for x in res if x.get("severity", "block") == "block"]
            if blocks:
                dec = "PROPOSED_ONLY" if any(x["id"] == "authority" for x in blocks) else "REJECTED_LINT"
                rejected.append({"card": c, "lint": res, "decision": dec})
            else:
                finalists.append(c)
        lost_worlds = round_robin(list({world_of[r["req_id"]]["world_id"]: world_of[r["req_id"]]
                                        for r in lost}.values()))
        head, tail = finalists[:self.race_size], finalists[self.race_size:]
        ranked, screen = self.race(champion, head, lost_worlds, f"r{ctx['round']}")
        cost = (planner.OPUS_STEP_USD if (cards or modes) and self.model_backend else 0.0)
        if self.model_backend and self.twin.name == "twin":
            cost += planner.HAIKU_CONV_USD * sum(v["twin"]["n"] for v in screen.values())
        proposer = self.proposer_label or "claude-opus-5-5"
        return {"finalists": ranked + tail, "rejected": rejected, "screen": screen, "lint": lints,
                "cost_usd": round(cost, 4), "proposer": proposer, "train": digest}
