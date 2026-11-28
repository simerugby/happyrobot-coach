"""The coach loop (STRATEGY §4): rounds of prepare -> gate -> KEEP|ROLLBACK -> ledger, with speculative
next rounds, bundles and twin bisect, the watch rollback, the final pick, LOCK and freeze.

The loop composes the other lanes through `Ports` and never imports them (CONTRACT: integration is L9's
and coach.py's job). Every non-deterministic step (model output, adapter result, run batch, clock read)
goes through the journal, so `run()` after a stop replays the done steps and redoes none of them.
"""
import copy
import dataclasses
import datetime as _dt
import os
import re
import threading
import time
from typing import Any, Callable, Optional

from .. import contracts
from . import planner, scheduler
from .journal import Journal
from .runner import PairRunner, Stopped

SLOT_CHAMPION, SLOT_CANDIDATE, SLOT_PREVIOUS, SLOT_LOCK, SLOT_V0 = (
    "bench-A", "bench-B1", "bench-B2", "bench-B3", "bench-V0")
LOCK_USES = 2          # STRATEGY §4 LOCK: 2 uses at most
LOCK_K = 3             # STRATEGY §4 LOCK: K=3
BUNDLE_SIZE = 3        # STRATEGY §4 Bundles: the top 3 screened bullets
NO_KEEP_MODE_SWITCH = 2  # STRATEGY §4 Stop: two rounds without a KEEP move to the next mode
NO_FINALIST_STOP = 2     # REVIEW-FINDINGS #37: stop after 2 rounds in a row without a finalist
LINT_MSGS = 5            # lint messages carried per rejected card into the retry (the proposer's digest)
# Named stop reasons (run()["stop_reason"]); a requested stop carries its signal name (SIGTERM, ...).
STOP_TIME_BOX, STOP_MAX_ROUNDS, STOP_DECISION_CAP, STOP_BUDGET = "time_box", "max_rounds", "decision_cap", "budget"
STOP_NO_FINALIST = "no_finalist"
STOP_LLM_ERROR = "llm_error"   # NIGHT2 #39: a model call kept failing after LLM_RETRIES backed-off retries
LLM_RETRIES, LLM_BACKOFF_S = 3, 60.0   # NIGHT2 #39: 60 s doubling, 3 retries, then a named stop
SPEC_JOIN_S = 5.0        # NIGHT2 #45: on a stop, wait this long for a speculation, then abandon its daemon thread


@dataclasses.dataclass
class Ports:
    """What the loop calls. coach.py wires the real lanes; tests wire coach.stubs plus fakes."""
    adapter: Any                                   # HRAdapter (L1)
    gate_sim: Any                                  # Simulator the gate runs on (PlatformSim, or TwinSim in tier C)
    twin: Any                                      # Simulator for bisect and the final pick (TwinSim)
    score: Callable                                # rec -> Outcome (L4, prereg and policy bound)
    decide: Callable                               # (pairs, aa, prereg, reg, n_max) -> Verdict (L5)
    lock_report: Callable                          # pairs -> {lift_pp, rel, ci, sign_p, n} (L5)
    prepare: Callable                              # (champion, ctx) -> {finalists, rejected, screen, cost_usd, proposer}
    apply: Callable                                # (paragraphs, op) -> paragraphs (L2)
    prompt_hash: Callable                          # paragraphs -> str (L2)
    ledger: Callable                               # (kind, body) -> rec (L8 append)
    worlds: dict                                   # split -> [World] (L3)
    prereg: dict                                   # Prereg
    aa: dict                                       # AABands
    tier: str = "A"
    sleep: Callable = time.sleep
    clock: Optional[Callable] = None               # -> datetime or ISO string, event-local wall clock
    robust_pick: Optional[Callable] = None         # cands -> id (L5); rank_pick when absent
    register_prompt: Optional[Callable] = None     # (prompt_hash, paragraphs): lets the twin seller find an arm's prompt
    regressions: Optional[Callable] = None         # (champion_arm, candidate_arm) -> [{champion, candidate}]: L5 reg
    base_slot: str = "main"
    git_sha: str = "unknown"
    panel: Optional[Callable] = None               # gate id -> [World]: the round's SELECT sample (panel.Panel)
    lint_bundle: Optional[Callable] = None         # (champion, card) -> [{id, severity, msg}]: L2 lint on a bundle


class _Halt(Exception):
    """A requested stop reached a safe point."""


class FreezeRefused(RuntimeError):
    """freeze would promote a prompt other than the one LOCK shipped (REVIEW-FINDINGS #3 #11)."""


def production_line(prod):
    """adapter.production() as the ledger and feed carry it: {main_id, pct, experiment_active}."""
    pct = next((t.get("pct") for t in prod.get("traffic", []) if t.get("id") == prod.get("main_id")), 0)
    return {"main_id": prod["main_id"], "pct": pct, "experiment_active": bool(prod.get("experiment_active"))}


def gate_prereg(prereg, worlds, n_scenarios):
    """The prereg one gate decides on (REVIEW-FINDINGS #4 #40): its guard carries this gate's own coverage,
    n_min = the panel's scenario count, worlds = the panel's world ids and archetypes = the panel's archetypes
    (NIGHT2 #1), so L5 answers CONTINUE (no KEEP, no guard rollback) until every panel scenario has run once and
    every archetype has a scored pair. Other guard keys pass through unchanged."""
    g = prereg.get("guard")
    g = dict(g) if isinstance(g, dict) else {"names": g}
    g.update(n_min=int(n_scenarios), worlds=sorted({w["world_id"] for w in worlds}),
             archetypes=sorted({w["archetype"] for w in worlds}))
    return dict(prereg, guard=g)


def redact(msg):
    """NIGHT2 #29: a lint message carried into the proposer's digest never states a policy number (the floor,
    the ceiling, a discount cap): every number becomes N."""
    return re.sub(r"\d[\d,]*(?:\.\d+)?", "N", str(msg))


def _llm_failure(e):
    """NIGHT2 #39: 'transient' or 'budget' for a model-call failure, else None. Matched by class name: the loop
    never imports the brain lane (coach.llm.LLMTransient, LLMError)."""
    names = {c.__name__ for c in type(e).__mro__}
    if "LLMError" not in names:
        return None
    text = str(e).lower()
    if "credit" in text or "billing" in text:
        return "budget"
    return "transient"


def words(paragraphs):
    return len(" ".join(contracts.text_leaves(paragraphs)).split())


def rank_pick(cands):
    """STRATEGY §4 Final pick: max of min(mean lift, worst-archetype lift); ties go to the shorter prompt."""
    return max(cands, key=lambda c: (min(c["mean_lift"], c["worst_lift"]), -c["words"]))["id"]


def _at(op, n):
    """The champion index an op acts on; an ADD without an index appends (index n)."""
    i = op.get("index")
    return n if i is None else int(i)


def bundle_members(cards):
    """The cards a bundle may carry, in their given order (REVIEW-FINDINGS #10 #38): never a RESTRUCTURE (it
    replaces the whole prompt, so the other bullets would vanish), and at most one UPDATE or REMOVE per
    champion paragraph (a second one would edit the first one's result)."""
    out, taken = [], set()
    for c in cards:
        op = c["op"]
        if op["op"] == "RESTRUCTURE":
            continue
        if op["op"] in ("UPDATE", "REMOVE"):
            if op.get("index") in taken:
                continue
            taken.add(op.get("index"))
        out.append(c)
    return out


def apply_cards(paragraphs, cards, apply):
    """Every card's op on the champion's own indices: applied in descending index order (an UPDATE or REMOVE
    before an ADD at the same index), so no op shifts a paragraph a later op points at."""
    n = len(paragraphs)
    order = sorted(range(len(cards)), key=lambda j: (-_at(cards[j]["op"], n),
                                                     0 if cards[j]["op"]["op"] in ("UPDATE", "REMOVE") else 1, j))
    p = paragraphs
    for j in order:
        p = apply(p, cards[j]["op"])
    return p


def make_bundle(cards, champion_paragraphs, apply):
    ids = [c["card_id"] for c in cards]
    if any(c["op"]["op"] == "RESTRUCTURE" for c in cards):
        raise ValueError("a bundle never carries a RESTRUCTURE (REVIEW-FINDINGS #10 #38)")
    p = apply_cards(champion_paragraphs, cards, apply)
    return contracts.validate("Card", {
        "card_id": "bundle-" + "+".join(ids), "mode": "bundle", "share": min(1.0, sum(c["share"] for c in cards)),
        "cause": "+".join(c["cause"] for c in cards), "op": {"op": "RESTRUCTURE", "paragraphs": p},
        "cited": [q for c in cards for q in c["cited"]],
        "predict": {"repair": max(c["predict"]["repair"] for c in cards),
                    "lift_pp": sum(c["predict"]["lift_pp"] for c in cards)},
        "bundle_of": ids})


class Coach:
    def __init__(self, ports, state_dir, *, auto_promote=False, journal_name="journal.jsonl", budget_usd=None,
                 iter_usd=0.0, max_decisions=None, label=None):
        self.ports = ports
        self.journal = Journal(os.path.join(state_dir, journal_name)) if state_dir else Journal(None)
        self.auto_promote = auto_promote   # promotion is an outward act: on only by the operator's choice
        # DECISIONS M1: no round starts once spend + one planned iteration would pass budget_usd, or once the
        # day's final gate verdicts reach max_decisions (planner decision_cap)
        self.budget_usd, self.iter_usd, self.max_decisions = budget_usd, float(iter_usd or 0.0), max_decisions
        self.label = label                 # VERDICT label: "LIVE" on the on-stage round (SCRIPT-3min)
        self.train_epoch = 0               # bumped by an empty round: the next round re-reads TRAIN afresh
        self.engine = "twin" if ports.tier == "C" else "platform"
        self.slots, self.verdicts, self.history, self.carry = {}, [], [], []
        self.champion, self.v0, self.watch_target, self.last_bisect = None, None, None, None
        self.gate_live, self.stopped, self.stop_reason = None, False, None
        self.counters = {"speculation_used": 0, "speculation_discarded": 0, "storms": 0}
        self.streak = {"no_keep": 0, "inconclusive": 0, "keeps": 0, "empty": 0}
        self.skip_modes = []
        self.retry = None      # after a round without finalists: its lint messages, for the next round (#37)
        self.last_keep = None  # the kept lever {card_id, mode, op}: the next bundle doubles down on it
        self._loaded = set(self.journal.data)   # steps an earlier process journaled (a restart's replay)
        self.attempts = 0      # final main-gate verdicts so far: the day-wide false-keep bound's union count
        self._stop = False
        self._spec = None
        self._ready = False
        self.replay_only = False   # True: rebuild state from the journal (lock); never start a speculation
        self.until = None          # run()'s time box: _sequential checks it before every batch (NIGHT2 #42)
        self._time_halt = self._llm_halt = False
        self.gated = {}            # champion prompt_hash -> card ids gated on it (NIGHT2 #7: never re-gated)

    # ------------------------------------------------------------ plumbing
    def request_stop(self, reason="stop"):
        """Cooperative stop (SIGTERM, SIGINT, STOP flag): the loop drains to the next safe point. NIGHT2 #22 #40:
        the stop also reaches the simulators, so a platform batch polling or waiting out a 429 ends too."""
        self._stop, self.stop_reason = True, reason
        for sim in (self.ports.gate_sim, self.ports.twin):
            fn = getattr(sim, "request_stop", None)
            if callable(fn):
                try:
                    fn()
                except Exception:   # a simulator that cannot stop still stops at the next batch boundary
                    pass

    def _past_deadline(self):
        return self.until is not None and not self.replay_only and _past(self._now(), self.until)

    def _now(self):
        t = self.ports.clock() if self.ports.clock else _dt.datetime.now()
        return t if isinstance(t, str) else t.replace(microsecond=0).isoformat()

    def _cost(self, claude_usd=0.0, hr_credits=0.0):
        return {"claude_usd": float(claude_usd), "hr_credits": float(hr_credits)}

    def _led(self, key, kind, *, engine=None, cost=None, **fields):
        body = {"engine": engine or self.engine, "tier": self.ports.tier,
                "decided_by": f"gate@{self.ports.git_sha}", "cost": cost or self._cost()}
        body.update({k: v for k, v in fields.items() if v is not None})

        def write():
            rec = self.ports.ledger(kind, copy.deepcopy(body))
            return rec.get("seq") if isinstance(rec, dict) else None
        return self.journal.once(f"ledger/{key}", write)

    def _slot(self, name):
        if name not in self.slots:
            self.slots[name] = self.journal.once(f"slot/{name}",
                                                 lambda: self.ports.adapter.make_slot(name, self.ports.base_slot))
        return self.slots[name]

    def _write(self, key, slot, paragraphs):
        def do():
            snap = self.ports.adapter.write_prompt(slot, paragraphs)
            got, want = self.ports.prompt_hash(snap["paragraphs"]), self.ports.prompt_hash(paragraphs)
            if got != want:
                raise contracts.Mismatch(f"{slot}: read-back hash {got[:12]} != written {want[:12]}")
            return got
        return self.journal.once(key, do)

    def _seal(self, key, slot, message):
        return self.journal.once(key, lambda: self.ports.adapter.seal(slot, message[:512]))

    def _champ(self, cid, slot, paragraphs, parent=None, promotion=None):
        return {"id": cid, "slot": slot, "paragraphs": copy.deepcopy(paragraphs),
                "prompt_hash": self.ports.prompt_hash(paragraphs), "words": words(paragraphs), "parent": parent,
                "promotion": promotion}

    def setup(self):
        if self._ready:
            return
        v0 = self.journal.once("v0", lambda: self.ports.adapter.read_agent(self.ports.base_slot)["paragraphs"])
        a = self._slot(SLOT_CHAMPION)
        # make_slot is idempotent by name: a slot left from an earlier run keeps its old prompt, so write v0
        self._write("setup/A-write", a, v0)
        self._seal("setup/A-seal", a, "v0")
        self.v0 = self._champ("v0", a, v0)
        self.champion = self.v0
        self._ready = True

    def _arm(self, role, champ_or_paragraphs, slot):
        p = champ_or_paragraphs["paragraphs"] if isinstance(champ_or_paragraphs, dict) else champ_or_paragraphs
        ph = self.ports.prompt_hash(p)
        if self.ports.register_prompt:
            self.ports.register_prompt(ph, p)
        return {"arm": role, "slot": slot, "prompt_hash": ph}

    # ------------------------------------------------------------ sequential gate
    def _batch_pairs(self, sim):
        return max(1, int(sim.capacity().get("concurrency", 2)) // 2)

    def _bound(self):
        """STRATEGY §4 Alpha: 1/L_keep per attempt (Ville), summed over the day's final gate verdicts."""
        return self.attempts / float(self.ports.prereg.get("L_keep") or contracts.L_KEEP)

    @staticmethod
    def _rates(pairs):
        """The candidate arm's close rates on the gate's pairs (a failed or null arm counts as no sale)."""
        per = {}
        for p in pairs:
            per.setdefault(p["archetype"], []).append(1 if p["candidate"]["sold"] == 1 else 0)
        allv = [x for v in per.values() for x in v]
        return {"select": sum(allv) / len(allv) if allv else 0.0,
                "per_arch": {s: sum(v) / len(v) for s, v in sorted(per.items())}}

    def _sequential(self, gid, champ_arm, cand_arm, *, sim, engine, worlds=None, n_max=None, cap_to_panel=False):
        """Pairs in batches until the gate decides -> (verdict, hr credits, candidate rates).
        No KEEP before every scenario ran once. At most n_max pairs are scheduled (each env-error pair's one
        re-queue rides on its slot), so an outage that fails every run cannot spin the gate forever.
        cap_to_panel: n_max is at most the panel's scenario count (watch and bisect, NIGHT2 #43 #46).
        Below PER_WORLD scenarios per world of room (n_max/2 < worlds x caps x models) each world runs fewer
        (cap, model) scenarios instead of the panel dropping whole archetypes (NIGHT2 #1).
        A scenario whose pair was dropped after its re-queue is covered by that failure (NIGHT2 #41): it leaves
        the gate's coverage (an ENV_EVENT coverage_blocked names it) and its failure reaches guard:run_fail.
        Past run()'s time box no new batch starts (NIGHT2 #42): the gate halts with stop_reason time_box."""
        pr = self.ports.prereg
        if worlds is None:
            worlds = self.ports.panel(gid) if self.ports.panel else self.ports.worlds["SELECT"]
        caps, advs = pr["caps"], pr["adversary_models"]
        n_max = n_max or pr["n_max"]
        per_world = scheduler.per_world_for(len(worlds), caps, advs, n_max)
        n_sc = scheduler.n_scenarios(worlds, caps, advs, per_world)
        if cap_to_panel:
            n_max = min(n_max, max(1, n_sc))
        gate_pr = gate_prereg(pr, worlds, n_sc)
        scen = scheduler.scenarios(worlds, caps, advs, per_world)
        blocked = set()
        runner = PairRunner(sim, self.ports.score, sleep=self.ports.sleep, should_stop=lambda: self._stop,
                            on_env=lambda ev: self._env(gid, ev))
        reg = (self.journal.once(f"{gid}/reg", lambda: list(self.ports.regressions(champ_arm, cand_arm)))
               if self.ports.regressions else [])
        pairs, failed, pending, next_idx, dropped, credits, b = [], [], [], 0, 0, 0.0, 0
        ok_sc = set()          # scenarios with a pair whose arms both ran: coverage counts only these (#5)
        size = self._batch_pairs(sim)
        while True:
            key = f"{gid}/b{b}"
            res = self.journal.get(key)
            if res is None:
                if self._stop:
                    raise _Halt()
                if self._past_deadline():
                    self._time_halt = True
                    raise _Halt()
                fresh = max(0, min(size - len(pending), n_max - next_idx))
                specs = pending + scheduler.schedule(worlds, caps, advs, fresh, start=next_idx, per_world=per_world)
                if not specs:
                    res = None
                else:
                    self._batch_no = b
                    try:
                        out = runner.run_batch(specs, champ_arm, cand_arm, engine, gid)
                    except Stopped:
                        raise _Halt()
                    cr = sum(float((r.get("platform") or {}).get("credits") or 0) for r in out["records"].values())
                    res = self.journal.put(key, {"pairs": out["pairs"], "requeue": out["requeue"],
                                                 "dropped": len(out["dropped"]), "next_idx": next_idx + fresh,
                                                 "credits": cr, "failed": out.get("failed", []),
                                                 "ok_idx": out.get("ok_idx", []),
                                                 "dropped_idx": [d["idx"] for d in out.get("dropped", [])]})
            if res is not None:
                prev = next_idx
                pairs += res["pairs"]
                failed += res.get("failed", [])
                ok = res["ok_idx"] if "ok_idx" in res else range(prev, res["next_idx"])  # a pre-#5 journal line
                ok_sc |= {i % n_sc for i in ok} if n_sc else set()
                pending, next_idx = res["requeue"], res["next_idx"]
                dropped += res["dropped"]
                credits += res["credits"]
                new_block = ({i % n_sc for i in res.get("dropped_idx", [])} - ok_sc - blocked) if n_sc else set()
                for i in sorted(new_block):
                    w, cap, adv = scen[i]
                    self._led(f"{gid}/coverage_blocked/{i}", "ENV_EVENT", event="coverage_blocked",
                              note=f"{gid}: scenario {w['world_id']}@{cap}@{adv} failed after its re-queue; "
                                   "it leaves this gate's coverage and its failure reaches guard:run_fail")
                blocked = (blocked | new_block) - ok_sc
                if new_block or (blocked and ok_sc & blocked):
                    live = {scen[i][0]["world_id"] for i in range(n_sc) if i not in blocked}
                    gate_pr = gate_prereg(pr, [w for w in worlds if w["world_id"] in live], n_sc - len(blocked))
                b += 1
            covered = len(ok_sc | blocked) >= n_sc and not pending
            # a pair dropped after its re-queue reaches the gate with its failed arm(s): guard:run_fail sees it
            v = self.ports.decide(pairs + failed, self.ports.aa, gate_pr, reg, n_max)
            exhausted = res is None or (next_idx >= n_max and not pending)
            if v["decision"] == "KEEP" and not covered:
                if not exhausted:
                    continue
                v = dict(v, decision="INCONCLUSIVE", reason="n_max")   # n_max ran out before full coverage
            if v["decision"] != "CONTINUE":
                return v, credits, self._rates(pairs)
            if exhausted:
                return dict(v, decision="INCONCLUSIVE", reason="n_max"), credits, self._rates(pairs)

    def _env(self, gid, ev):
        if ev["event"] == "storm_start":
            self.counters["storms"] += 1
        self._led(f"{gid}/b{getattr(self, '_batch_no', 0)}/{ev['event']}", "ENV_EVENT", engine=self.engine,
                  event=ev["event"], note=f"{ev.get('engine')} storm: pauses {ev.get('pauses', [])}")

    # ------------------------------------------------------------ prepare and speculation
    def _ctx(self, n, speculative, live_mode=None):
        """prepare()'s input. A speculation (live_mode = the live gate's card mode) predicts the state after a
        no-KEEP round, the mode switch included; a KEEP changes the champion and so the key anyway."""
        nk, skip = self.streak["no_keep"], list(self.skip_modes)
        if live_mode is not None:
            nk += 1
            if nk >= NO_KEEP_MODE_SWITCH and live_mode not in skip:
                skip.append(live_mode)
        ctx = {"round": n, "speculative": speculative, "no_keep_streak": nk, "keeps": self.streak["keeps"],
               "skip_modes": skip}
        if self.train_epoch:
            ctx["train_epoch"] = self.train_epoch   # absent at 0: round keys before any empty round stay put
        if self.retry and not speculative:
            ctx["retry"] = copy.deepcopy(self.retry)   # the empty round's lint messages (#37)
        if self.last_keep:
            ctx["double_down"] = dict(self.last_keep)   # AI-ALPHA 2: push the kept lever further
        return ctx

    def _prep_key(self, n, champ, ctx):
        """A prepared round is reusable only for the same champion and the same input."""
        digest = contracts.canonical_hash({k: v for k, v in ctx.items() if k != "speculative"})
        return f"prep/{n}@{champ['prompt_hash']}#{digest[:16]}"

    def _start_speculation(self, n, live_mode):
        champ, ctx = copy.deepcopy(self.champion), self._ctx(n, True, live_mode=live_mode)
        key = self._prep_key(n, self.champion, ctx)
        if key in self.journal:
            return
        box = {}

        def work():
            try:
                self.journal.once(key, lambda: dict(self.ports.prepare(champ, ctx), speculative=True))
            except BaseException as e:  # a failed speculation falls back to a fresh prepare
                box["error"] = repr(e)
        t = threading.Thread(target=work, name=f"speculate-r{n}", daemon=True)
        t.start()
        self._spec = (n, key, t, box)

    def _join_speculation(self, timeout=None):
        """Wait for the speculation; with a timeout (a stop, NIGHT2 #45) a thread still running is abandoned:
        it is a daemon and its journal key is written only when it finishes, so a resume redoes it."""
        if self._spec:
            self._spec[2].join(timeout)
            spec, self._spec = self._spec, None
            return spec
        return None

    def _may_speculate(self):
        """NIGHT2 #45: a speculation is spent money; start one only when the next round can still run: no cap
        reached, two planned iterations inside the budget, and not past the time box."""
        if self._cap_reason() or self._stop:
            return False
        if self.budget_usd is not None and self.spent_usd() + 2 * self.iter_usd > self.budget_usd + 1e-9:
            return False
        return not self._past_deadline()

    def _prepare(self, n):
        spec = self._join_speculation()
        champ, ctx = copy.deepcopy(self.champion), self._ctx(n, False)
        key = self._prep_key(n, self.champion, ctx)
        if spec and spec[0] == n:
            if spec[1] == key and key in self.journal:
                self.counters["speculation_used"] += 1
            else:
                self.counters["speculation_discarded"] += 1
        elif key not in self.journal and self.journal.keys(f"prep/{n}@"):
            self.counters["speculation_discarded"] += 1   # replay: a speculation made on another champion or input
        return self.journal.once(key, lambda: self._prepare_call(champ, ctx, n))

    def _prepare_call(self, champ, ctx, n):
        """NIGHT2 #39: a model-call failure never ends the process. A transient one (529, 429, timeout) gets an
        ENV_EVENT and LLM_RETRIES retries, LLM_BACKOFF_S doubling; then the run stops (llm_error). A credit or
        billing refusal stops it at once as the budget stop."""
        wait = LLM_BACKOFF_S
        for attempt in range(LLM_RETRIES + 1):
            try:
                return self.ports.prepare(champ, ctx)
            except Exception as e:
                kind = _llm_failure(e)
                if kind is None:
                    raise
                last = attempt == LLM_RETRIES or kind == "budget"
                self._led(f"r{n}/llm/{attempt}@{champ['prompt_hash'][:12]}", "ENV_EVENT", event="llm_error",
                          note=f"round {n} prepare: {type(e).__name__}: {str(e)[:200]}"
                               + ("" if last else f"; retry {attempt + 1} of {LLM_RETRIES} in {wait:.0f} s"))
                if last:
                    self.stop_reason = STOP_BUDGET if kind == "budget" else STOP_LLM_ERROR
                    self._llm_halt = True
                    raise _Halt()
                if self._stop:
                    raise _Halt()
                self.ports.sleep(wait)
                wait *= 2

    # ------------------------------------------------------------ the loop
    def spent_usd(self):
        """Claude spend so far: every journaled prepare, discarded speculations included, plus the twin
        conversations of gates, watches and bisect tests run on a model-backed twin (NIGHT2 #21 #43 #44)."""
        prep = sum(float((self.journal.get(k) or {}).get("cost_usd") or 0.0) for k in self.journal.keys("prep/"))
        twin = sum(float(self.journal.get(k) or 0.0) for k in self.journal.keys("spend/"))
        return round(prep + twin, 6)

    def _twin_usd(self, sim, pairs):
        """Claude cost of `pairs` twin pairs (two conversations each) on a model-backed twin, else 0."""
        return planner.HAIKU_CONV_USD * 2 * int(pairs) if getattr(sim, "name", "") == "twin" else 0.0

    def _cap_reason(self):
        if self.max_decisions is not None and self.attempts >= self.max_decisions:
            return STOP_DECISION_CAP
        if self.budget_usd is not None and self.spent_usd() + self.iter_usd > self.budget_usd + 1e-9:
            return STOP_BUDGET
        return None

    def run(self, until=None, max_rounds=None):
        """Rounds until a named stop: `until` (HH:MM or datetime), max_rounds, the decision or budget cap,
        no_finalist, or a requested stop. A round without finalists is retried once: the next round re-reads
        TRAIN with the lint messages and skips the rejected modes; a second empty round in a row stops the run
        (no_finalist), and a restart after that stop retries again instead of replaying it (#37)."""
        if until is None and max_rounds is None:
            raise ValueError("run() needs until or max_rounds: it stops only at the time box or a named stop")
        self.setup()
        self.until = until
        self._time_halt = self._llm_halt = False
        n, reason = 1, None
        try:
            while True:
                if max_rounds is not None and n > max_rounds:
                    reason = STOP_MAX_ROUNDS
                    break
                if f"r{n}/now" not in self.journal:
                    if self._stop:
                        raise _Halt()
                    reason = self._cap_reason()
                    if reason:
                        break
                    now = self._now()
                    if until is not None and _past(now, until):
                        reason = STOP_TIME_BOX
                        break
                    self.journal.put(f"r{n}/now", now)
                self._round(n, max_rounds)
                n += 1
                if self.streak["empty"] >= NO_FINALIST_STOP:
                    if f"r{n - 1}/stop" in self._loaded:
                        self.streak["empty"] = 0    # an earlier process stopped here: this restart is the retry
                    else:
                        self.journal.once(f"r{n - 1}/stop", lambda: STOP_NO_FINALIST)
                        reason = STOP_NO_FINALIST
                        break
        except _Halt:
            self.stopped = True
            self._halted_gate()
            if not self._stop and self._time_halt:
                reason = STOP_TIME_BOX
            elif not self._stop and self._llm_halt:
                reason = self.stop_reason
        finally:
            self._join_speculation(SPEC_JOIN_S if (self._stop or self.stopped) else None)
            self.gate_live = None
        if self._stop:
            self.stopped = True
        else:
            self.stop_reason = reason
        cov = getattr(self.ports.panel, "coverage", None)
        return {"rounds": n - 1, "champion": self.champion["id"], "verdicts": len(self.verdicts),
                "stopped": self.stopped, "stop_reason": self.stop_reason, "counters": dict(self.counters),
                "spent_usd": self.spent_usd(), "select_coverage": cov() if cov else None}

    def _halted_gate(self):
        """NIGHT2 #14: a gate a stop or the time box halted between batches gets an ENV_EVENT gate_halted line
        naming the candidate and its pairs so far (the CHANGELOG shows HALTED, never PENDING for good). The
        candidate slot keeps the candidate: a resume re-runs the gate from its journal and its once-keyed write
        is not redone (a reset here would leave the resumed gate running the champion on both arms)."""
        gid = self.gate_live
        if not gid or self.replay_only or f"{gid}/verdict" in self.journal:
            return
        done = [self.journal.get(k) for k in self.journal.keys(f"{gid}/b")]
        pairs = sum(len(r.get("pairs", [])) for r in done if isinstance(r, dict))
        self._led(f"{gid}/halted/{len(done)}", "ENV_EVENT", event="gate_halted",
                  note=f"gate {gid} halted ({self.stop_reason or STOP_TIME_BOX}) after {len(done)} batches, "
                       f"{pairs} pairs; its candidate has no verdict")

    def rounds_done(self):
        """Rounds whose outcome is journaled: a final VERDICT line or a NO_FINALIST line."""
        done = 0
        for k in self.journal.keys("ledger/r"):
            head, _, tail = k[len("ledger/r"):].partition("/")
            num = head.split("-", 1)[0]
            if num.isdigit() and (tail == "VERDICT" or tail == "none"):
                done = max(done, int(num))
        return done

    def replay(self):
        """Rebuild champion, history and verdicts from the journal; makes no new run or write."""
        self.replay_only = True
        try:
            n = self.rounds_done()
            return self.run(max_rounds=n) if n else (self.setup() or {"rounds": 0, "champion": self.champion["id"]})
        finally:
            self.replay_only = False

    def _round(self, n, max_rounds):
        prep = self._prepare(n)
        self.retry = None
        for r in prep.get("rejected", []):
            c = r.get("card") or {}
            valid = contracts.is_valid("Card", c)
            self._led(f"r{n}/rej/{c.get('card_id')}", "CANDIDATE", candidate_id=c.get("card_id"),
                      parent=self.champion["id"], card=c if valid else None,
                      diff=self._diff(c["op"]) if valid else None,
                      lint=r.get("lint", []), decision=r.get("decision", "REJECTED_LINT"),
                      proposer=prep.get("proposer") or "none")
        finalists, self.carry = self.carry + list(prep.get("finalists", [])), []
        if not finalists:
            self._led(f"r{n}/none", "CANDIDATE", candidate_id=f"r{n}-none", parent=self.champion["id"],
                      decision="NO_FINALIST", lint=[], proposer=prep.get("proposer") or "none",
                      cost=self._cost(prep.get("cost_usd", 0.0)))
            self._empty_round(prep, n)
            return False
        due = planner.bundle_due(self.ports.tier, self.streak["inconclusive"], self.journal.get(f"r{n}/now"),
                                 self.streak["keeps"])
        members = self._bundle_pick(finalists) if due else []
        card = None
        if len(members) >= 2:
            card = make_bundle(members, self.champion["paragraphs"], self.ports.apply)
            if self._bundle_rejected(n, card, prep):
                card, members = None, []
        if card is None:
            card, members = finalists[0], []
        self.gate_live = f"r{n}-{card['card_id']}"   # set before the speculation starts: it runs during this gate
        replaying = f"r{n}-{card['card_id']}/verdict" in self.journal   # a known verdict: nothing to overlap
        if (max_rounds is None or n < max_rounds) and not self.replay_only and not replaying:
            self._start_speculation(n + 1, card["mode"])
        v = self.gate(card, n, prep)
        self.streak["empty"] = 0
        d = v["decision"]
        self.streak["inconclusive"] = self.streak["inconclusive"] + 1 if d == "INCONCLUSIVE" else 0
        if d == "KEEP":
            self.streak["no_keep"], self.streak["keeps"] = 0, self.streak["keeps"] + 1
            self.watch()      # REVIEW-FINDINGS #7 #13: re-test the new champion against the previous one
        else:
            self.streak["no_keep"] += 1
            if self.streak["no_keep"] >= NO_KEEP_MODE_SWITCH and card["mode"] not in self.skip_modes:
                self.skip_modes.append(card["mode"])
        if d == "ROLLBACK" and card.get("bundle_of"):
            self.bisect(members, f"r{n}")
        return True

    def _bundle_pick(self, finalists):
        """The bundle's bullets: the top BUNDLE_SIZE bundle_members in race order, one of them on the kept
        lever's (mode, op) when a finalist has it (AI-ALPHA 2: double down on a kept lever)."""
        pool = bundle_members(finalists)
        top = pool[:BUNDLE_SIZE]
        lk = self.last_keep
        same = lambda c: lk and (c["mode"], c["op"]["op"]) == (lk["mode"], lk["op"])  # noqa: E731
        if lk and len(top) >= 2 and not any(same(c) for c in top):
            more = next((c for c in pool[BUNDLE_SIZE:] if same(c)), None)
            if more is not None:
                top = top[:-1] + [more]
        return top

    def _bundle_rejected(self, n, card, prep):
        """REVIEW-FINDINGS #38: the composed bundle is linted before the gate; a blocking item rejects it (its
        own REJECTED_LINT line) and the round gates its top finalist alone."""
        if not self.ports.lint_bundle:
            return False
        lint = self.journal.once(f"r{n}/bundle-lint/{card['card_id']}",
                                 lambda: list(self.ports.lint_bundle(self.champion, card)))
        blocks = [x for x in lint if x.get("severity", "block") == "block"]
        if not blocks:
            prep.setdefault("lint", {})[card["card_id"]] = lint
            return False
        self._led(f"r{n}/rej/{card['card_id']}", "CANDIDATE", candidate_id=card["card_id"],
                  parent=self.champion["id"], card=card, diff=self._diff(card["op"]), lint=lint,
                  decision="REJECTED_LINT", proposer=prep.get("proposer") or "none")
        return True

    def _empty_round(self, prep, n):
        """REVIEW-FINDINGS #37: a round without finalists is retried once. The next round re-reads TRAIN (fresh
        conversations), carries this round's lint messages (ctx retry) and skips the modes whose cards were
        rejected, else this round's top mode; once every mode is skipped, all come back. run() stops after
        NO_FINALIST_STOP such rounds in a row."""
        self.streak["empty"] += 1
        self.train_epoch += 1
        lint, rejected_modes = [], []
        for r in prep.get("rejected") or []:
            c = r.get("card") or {}
            msgs = [f"{x.get('id')}: {x.get('msg')}" for x in r.get("lint") or []
                    if x.get("severity", "block") == "block"]
            lint.append({"card_id": c.get("card_id"), "mode": c.get("mode"),
                         "decision": r.get("decision", "REJECTED_LINT"), "lint": msgs[:LINT_MSGS]})
            if c.get("mode") and c["mode"] not in rejected_modes:
                rejected_modes.append(c["mode"])
        self.retry = {"after_round": n, "rejected": lint} if lint else None
        modes = (prep.get("train") or {}).get("modes") or []
        skip = rejected_modes or modes[:1]
        if skip and not set(modes) <= set(skip):
            self.skip_modes += [m for m in skip if m not in self.skip_modes]
        elif self.skip_modes or skip:
            self.skip_modes = []   # skipping would leave the retry no mode: all come back, with the lint messages

    def _diff(self, op):
        """The frozen diff of an op on the champion; an op that does not apply has none."""
        champ = self.champion
        try:
            after = self.ports.apply(champ["paragraphs"], op)
        except Exception:
            return None
        return {"before": champ["paragraphs"], "after": after, "words_delta": words(after) - champ["words"]}

    def gate(self, card, n, prep=None):
        prep = prep or {}
        gid = f"r{n}-{card['card_id']}"
        self.gate_live = gid
        champ = self.champion
        after = self.ports.apply(champ["paragraphs"], card["op"])
        self._led(f"{gid}/CANDIDATE", "CANDIDATE", candidate_id=card["card_id"], parent=champ["id"], card=card,
                  diff={"before": champ["paragraphs"], "after": after,
                        "words_delta": words(after) - champ["words"]},
                  screen=(prep.get("screen") or {}).get(card["card_id"]), proposer=prep.get("proposer") or "none",
                  lint=(prep.get("lint") or {}).get(card["card_id"], []),
                  cost=self._cost(prep.get("cost_usd", 0.0)))
        b1 = self._slot(SLOT_CANDIDATE)
        self._write(f"{gid}/write", b1, after)
        commit = self._seal(f"{gid}/seal", b1, f"candidate {card['card_id']} on {champ['id']}")
        v, credits, rates = self.journal.get(f"{gid}/verdict") or self._sequential(
            gid, self._arm("champion", champ, champ["slot"]), self._arm("candidate", after, b1),
            sim=self.ports.gate_sim, engine=self.engine)
        self.journal.once(f"{gid}/verdict", lambda: [v, credits, rates])
        self.verdicts.append(v)
        self.attempts += 1
        cost = self._cost(hr_credits=credits)
        if v["decision"] == "KEEP":
            a = champ["slot"]
            self._write(f"{gid}/A-write", a, after)
            cid = self._seal(f"{gid}/A-seal", a, f"KEEP {card['card_id']}: k={v['k']} m={v['m']} L={v['L']:.1f}")
            self._led(f"{gid}/VERDICT", "VERDICT", candidate_id=card["card_id"], parent=champ["id"],
                      verdict=v, decision="KEPT", platform_refs={"commit": cid}, cost=cost, rates=rates,
                      day_false_keep_bound=self._bound(), label=self.label)
            new = self._champ(card["card_id"], a, after, parent=champ["id"], promotion=champ.get("promotion"))
            if self.auto_promote and self.engine == "twin":   # REVIEW-FINDINGS #9 #51: no platform veto in tier C
                self._led(f"{gid}/HUMAN_STEP", "HUMAN_STEP", candidate_id=card["card_id"],
                          note="tier C KEEP is twin-only (no platform veto, no Spearman check: REVIEW-FINDINGS #9); "
                               "not promoted; promote by hand only after a platform check")
            elif self.auto_promote:
                promo = self.journal.once(f"{gid}/promote", lambda: self.ports.adapter.promote(a))
                kind = "HUMAN_STEP" if promo.get("kind") == "human_step" else "PROMOTE"
                extra = ({"note": f"publish {promo.get('id')} in the UI (engine v2)"} if kind == "HUMAN_STEP"
                         else {"production": production_line(self.ports.adapter.production())})
                self._led(f"{gid}/{kind}", kind, candidate_id=card["card_id"],
                          platform_refs={"deployment": promo.get("id")}, **extra)
                new["promotion"] = promo if kind == "PROMOTE" else champ.get("promotion")
            self.history.append(new)
            self.watch_target = (new, champ)
            self.champion = new
            self.last_keep = ({"card_id": card["card_id"], "mode": card["mode"], "op": card["op"]["op"]}
                              if not card.get("bundle_of") else None)
        else:
            self._write(f"{gid}/reset", b1, champ["paragraphs"])
            dec = "INCONCLUSIVE" if v["decision"] == "INCONCLUSIVE" else "ROLLED_BACK"
            self._led(f"{gid}/VERDICT", "VERDICT", candidate_id=card["card_id"], parent=champ["id"],
                      verdict=v, decision=dec, platform_refs={"commit": commit}, cost=cost,
                      day_false_keep_bound=self._bound(), label=self.label)
        self.gate_live = None
        return v

    # ------------------------------------------------------------ bundles: twin bisect
    def _twin_gate(self, key, paragraphs):
        v, _, rates = self.journal.get(f"{key}/verdict") or self._sequential(
            key, self._arm("champion", self.champion, self.champion["slot"]), self._arm("candidate", paragraphs,
                                                                                     "twin"),
            sim=self.ports.twin, engine="twin")
        self.journal.once(f"{key}/verdict", lambda: [v, 0.0, rates])
        return v

    def bisect(self, cards, prefix):
        """Split a rejected bundle on the twin until each harmful bullet stands alone (culprits);
        the bullets of halves that pass go back to the queue (carry)."""
        culprits, clean = [], []

        def para(sub):
            return apply_cards(self.champion["paragraphs"], sub, self.ports.apply)

        def test(sub):
            return self._twin_gate(f"{prefix}/bisect/" + "+".join(c["card_id"] for c in sub), para(sub))

        def rec(sub, v=None):
            if len(sub) == 1:
                v = v or test(sub)
                if v["decision"] == "ROLLBACK":
                    culprits.append(sub[0])
                    self._led(f"{prefix}/bisect/{sub[0]['card_id']}/VERDICT", "VERDICT", engine="twin",
                              candidate_id=sub[0]["card_id"], parent=self.champion["id"], verdict=v,
                              decision="ROLLED_BACK", day_false_keep_bound=self._bound())
                else:
                    clean.append(sub[0])
                return
            mid = len(sub) // 2
            for half in (sub[:mid], sub[mid:]):
                hv = test(half)
                if hv["decision"] == "ROLLBACK":
                    rec(half, hv if len(half) == 1 else None)
                else:
                    clean.extend(half)
        rec(list(cards))
        order = [c["card_id"] for c in cards]
        clean.sort(key=lambda c: order.index(c["card_id"]))
        self.last_bisect = {"culprits": [c["card_id"] for c in culprits], "clean": [c["card_id"] for c in clean]}
        self.carry = clean
        return self.last_bisect

    # ------------------------------------------------------------ watch
    def watch(self, max_pairs=None):
        """Re-test the new champion against the previous one; a reversed L >= 20 rolls back."""
        if not self.watch_target:
            return None
        new, prev = self.watch_target
        wid = f"watch-{new['id']}"
        b2 = self._slot(SLOT_PREVIOUS)
        self._write(f"{wid}/write", b2, prev["paragraphs"])
        self._seal(f"{wid}/seal", b2, f"previous {prev['id']} for watch on {new['id']}")
        v, credits, _ = self.journal.get(f"{wid}/verdict") or self._sequential(
            wid, self._arm("champion", new, new["slot"]), self._arm("previous", prev, b2),
            sim=self.ports.gate_sim, engine=self.engine, n_max=max_pairs)
        self.journal.once(f"{wid}/verdict", lambda: [v, credits, None])
        self.watch_target = None
        if v["decision"] != "KEEP":     # the previous champion is not better with L >= 20: the KEEP holds
            return {"decision": "HELD", "verdict": v}
        self._write(f"{wid}/A-write", new["slot"], prev["paragraphs"])
        cid = self._seal(f"{wid}/A-seal", new["slot"], f"watch reversal: back to {prev['id']}")
        if new.get("promotion") and (new["promotion"].get("id") != (prev.get("promotion") or {}).get("id")):
            self.journal.once(f"{wid}/rollback", lambda: self.ports.adapter.rollback(new["promotion"]))
        rv = dict(v, decision="ROLLBACK", reason="watch_reversal")
        self._led(f"{wid}/ROLLBACK", "ROLLBACK", candidate_id=new["id"], parent=prev["id"], verdict=rv,
                  reason="watch_reversal", production=production_line(self.ports.adapter.production()),
                  platform_refs={"commit": cid}, cost=self._cost(hr_credits=credits))
        self.champion = prev
        self.history = [h for h in self.history if h["id"] != new["id"]]
        if self.last_keep and self.last_keep["card_id"] == new["id"]:
            self.last_keep = None     # the lever is refuted: no double down on it
        return {"decision": "ROLLED_BACK", "verdict": rv}

    # ------------------------------------------------------------ final pick
    def _measure(self, key, paragraphs, worlds, replicates, sim):
        pr = self.ports.prereg
        n = scheduler.n_scenarios(worlds, pr["caps"], pr["adversary_models"]) * replicates

        def do():
            runner = PairRunner(sim, self.ports.score, sleep=self.ports.sleep)
            specs = scheduler.schedule(worlds, pr["caps"], pr["adversary_models"], n)
            out = runner.run_batch(specs, self._arm("v0", self.v0, "twin-v0"),
                                   self._arm("candidate", paragraphs, "twin"), "twin", key)
            return out["pairs"]
        return self.journal.once(key, do)

    def final_pick(self, champions=None, replicates=1, splits=("SELECT", "OOD", "PERTURB")):
        self.setup()
        champions = champions if champions is not None else self.history
        ranked = []
        for c in champions:
            per, allp = {}, []
            for s in splits:
                ws = self.ports.worlds.get(s) or []
                if not ws:
                    continue
                pairs = self._measure(f"pick/{c['id']}/{s}", c["paragraphs"], ws, replicates, self.ports.twin)
                allp += pairs
                for p in pairs:
                    per.setdefault((s, p["archetype"]), []).append(p["candidate"]["sold"] - p["champion"]["sold"])
            lift = lambda d: 100.0 * sum(x or 0 for x in d) / len(d)  # noqa: E731
            # L5 robust_pick reads {id, pairs (candidate vs v0), words}; rank_pick reads the lifts
            ranked.append({"id": c["id"], "pairs": allp,
                           "mean_lift": lift([p["candidate"]["sold"] - p["champion"]["sold"]
                                              for p in allp]) if allp else 0.0,
                           "worst_lift": min((lift(d) for d in per.values()), default=0.0),
                           "words": words(c["paragraphs"])})
        if not ranked:
            return {"id": "v0", "ranked": []}
        pick = (self.ports.robust_pick or rank_pick)(ranked)
        return {"id": pick, "ranked": [{k: v for k, v in c.items() if k != "pairs"} for c in ranked]}

    # ------------------------------------------------------------ LOCK
    def _lock_pairs(self, paragraphs, K):
        pr = self.ports.prereg
        ws = self.ports.worlds["LOCK"]
        slot = self._slot(SLOT_LOCK)
        ph = self.ports.prompt_hash(paragraphs)
        self._write(f"lock/{ph}/write", slot, paragraphs)
        self._seal(f"lock/{ph}/seal", slot, f"LOCK candidate {ph[:12]}")
        v0slot = self._slot(SLOT_V0)
        # a fork takes main's sealed prompt (and an old slot keeps its own): the v0 arm must run v0
        self._write("lock/v0/write", v0slot, self.v0["paragraphs"])
        self._seal("lock/v0/seal", v0slot, "v0 for LOCK")
        n = scheduler.n_scenarios(ws, pr["caps"], pr["adversary_models"]) * K

        def do():
            runner = PairRunner(self.ports.gate_sim, self.ports.score, sleep=self.ports.sleep)
            specs = scheduler.schedule(ws, pr["caps"], pr["adversary_models"], n)
            out, pairs = None, []
            while specs:
                out = runner.run_batch(specs, self._arm("v0", self.v0, v0slot), self._arm("candidate", paragraphs,
                                                                                         slot),
                                       self.engine, f"lock-{ph[:12]}")
                pairs += out["pairs"]
                specs = out["requeue"]
            return pairs
        return self.journal.once(f"lock/{ph}/pairs", do)

    def lock_uses(self):
        return sorted(self.journal.keys("lock/use/"))

    def _find_use(self, champ):
        """(index, use) of the LOCK use already spent on this prompt, or None: a re-run reuses it."""
        ph = self.ports.prompt_hash(champ["paragraphs"])
        for k in self.lock_uses():
            u = self.journal.get(k)
            if u.get("prompt_hash") == ph:
                return int(k.rsplit("/", 1)[1]), u
        return None

    def _lock_line(self, i, use):
        lock = {k: use[k] for k in ("lift_pp", "ci", "n", "rel", "sign_p") if use.get(k) is not None}
        self._led(f"lock/use/{i}", "LOCK", candidate_id=use["id"], lock=lock)

    def _lock_use(self, champ, K):
        found = self._find_use(champ)
        if found:
            self._lock_line(*found)      # once-keyed: writes the line only if a stop fell between use and line
            return found[1]
        used = self.lock_uses()
        if len(used) >= LOCK_USES:
            raise RuntimeError(f"LOCK used {len(used)} times; {LOCK_USES} at most (STRATEGY §4)")
        pairs = self._lock_pairs(champ["paragraphs"], K)
        rep = dict(self.ports.lock_report(pairs))
        ci = rep.get("ci") or [None, None]
        ship = rep["lift_pp"] > 0
        sig = ship and ci[0] is not None and ci[0] > 0
        use = {**rep, "id": champ["id"], "prompt_hash": self.ports.prompt_hash(champ["paragraphs"]), "ship": ship,
               "significant": sig}
        i = len(used)
        self.journal.put(f"lock/use/{i}", use)
        self._lock_line(i, use)
        return use

    def lock(self, pick, previous=None, K=LOCK_K):
        """STRATEGY §4 LOCK: the pick against v0, K=3. Ship if the point estimate is > 0; claim significance
        only if the CI excludes 0; otherwise LOCK the previous champion. Two uses at most; a re-run after a
        stop or a finished LOCK reuses the uses already spent and spends no new one."""
        self.setup()
        uses = [self._lock_use(pick, K)]
        if not uses[0]["ship"] and previous is not None and (
                self._find_use(previous) or len(self.lock_uses()) < LOCK_USES):
            uses.append(self._lock_use(previous, K))
        shipped = next((u for u in uses if u["ship"]), None)
        ship_p = (pick if shipped is uses[0] else previous)["paragraphs"] if shipped else self.v0["paragraphs"]
        seal = self._seal_ship(shipped["id"] if shipped else "v0", ship_p)
        return {"uses": uses, "ship": shipped["id"] if shipped else "v0",
                "significant": bool(shipped and shipped["significant"]), "ship_hash": seal["prompt_hash"]}

    def _seal_ship(self, ship_id, paragraphs):
        """REVIEW-FINDINGS #3 #11: LOCK writes and seals the prompt it ships into the champion slot and journals
        {id, prompt_hash, adapter_hash, seal}; freeze promotes that slot only while it still holds that hash."""
        ph = self.ports.prompt_hash(paragraphs)
        slot = self._slot(SLOT_CHAMPION)
        self._write(f"lock/ship@{ph}/write", slot, paragraphs)
        sid = self._seal(f"lock/ship@{ph}/seal", slot, f"LOCK ship {ship_id}")
        rec = self.journal.once("lock/ship", lambda: {
            "id": ship_id, "prompt_hash": ph, "seal": sid,
            "adapter_hash": self.ports.adapter.read_agent(slot)["prompt_hash"]})
        if rec["prompt_hash"] != ph:
            raise RuntimeError(f"LOCK already shipped {rec['id']} ({rec['prompt_hash'][:12]}), not {ship_id}")
        return rec

    def lock_seal(self):
        """The journaled LOCK ship seal, or None before any LOCK."""
        return self.journal.get("lock/ship")

    # ------------------------------------------------------------ freeze
    def _seal_check(self, slot, require_lock):
        """None when freeze may promote the champion slot, else the refusal (REVIEW-FINDINGS #3 #11): once LOCK
        sealed a prompt the slot must hold exactly it; before any LOCK, require_lock (the CLI) allows only v0
        (a day without a KEEP ships v0), never an unLOCKed KEEP."""
        seal = self.lock_seal()
        if seal is None and not require_lock:
            return None
        try:
            snap = self.ports.adapter.read_agent(slot) if slot else None
        except contracts.HRError as e:
            return f"the champion slot {slot} does not read back ({e})"
        if seal is None:
            v0 = self.journal.get("v0")
            if snap and v0 is not None and self.ports.prompt_hash(snap["paragraphs"]) == self.ports.prompt_hash(v0):
                return None
            return "no LOCK seal in the journal and the champion slot is not v0: run `lock` first"
        got = snap["prompt_hash"] if snap else None
        if got != seal.get("adapter_hash"):
            return (f"the champion slot holds {str(got)[:12]}, but LOCK shipped {seal['id']} "
                    f"({str(seal.get('adapter_hash'))[:12]}): re-run `lock`, which re-seals the shipped prompt")
        return None

    def freeze(self, check=False, out=print, require_lock=False):
        """Production to 100% champion, no experiment; prints production() either way. Once a LOCK has sealed
        its shipped prompt, freeze refuses (FreezeRefused) while the champion slot holds any other prompt;
        require_lock (the CLI) also refuses an unLOCKed champion other than v0."""
        import json
        ad = self.ports.adapter
        known = self.champion["slot"] if self.champion else self.journal.get(f"slot/{SLOT_CHAMPION}")
        if check:
            prod = ad.production()
            seal = self.lock_seal()
            why = self._seal_check(known, require_lock)
            out(f"freeze --check: would put 100% on the champion ({self.champion['id'] if self.champion else 'current'})"
                ", experiment off" + (f"; LOCK seal {seal['id']} {seal['prompt_hash'][:12]}" if seal else
                                      "; no LOCK seal"))
            if why:
                out(f"freeze --check: would refuse: {why}")
            out("production: " + json.dumps(prod, sort_keys=True))
            return {"production": prod, "action": "none", "refuse": why}
        if require_lock and not known:
            raise FreezeRefused(self._seal_check(None, True))     # no run in this journal: no slot is created
        # no setup(): it writes v0 into the champion slot, and freeze must promote what that slot holds
        slot = known or self._slot(SLOT_CHAMPION)
        why = self._seal_check(slot, require_lock)
        if why:
            raise FreezeRefused(why)
        prod = ad.production()
        champ_hash = ad.read_agent(slot)["prompt_hash"]
        label = self.champion["id"] if self.champion else f"champion@{champ_hash[:12]}"
        action = "none"
        if prod.get("prompt_hash") != champ_hash or prod.get("experiment_active") or \
                [t.get("pct") for t in prod.get("traffic", [])] != [100]:
            promo = self.journal.once(f"freeze/promote@{champ_hash}", lambda: ad.promote(slot))
            action = promo.get("kind")
            if action == "human_step":
                self._led(f"freeze/human@{champ_hash}", "HUMAN_STEP", candidate_id=label,
                          platform_refs={"version": promo.get("id")},
                          note=f"publish version {promo.get('id')} in the HappyRobot UI (engine v2)")
                out(f"HUMAN STEP: publish version {promo.get('id')} in the HappyRobot UI, then re-run freeze --check")
        prod = ad.production()
        self._led(f"freeze/{prod['main_id']}@{champ_hash}", "FREEZE", candidate_id=label,
                  platform_refs={"deployment": prod["main_id"]}, production=production_line(prod))
        out("production: " + json.dumps(prod, sort_keys=True))
        return {"production": prod, "action": action}


def _past(now, until):
    """now (ISO string or datetime) is at or past until: a datetime compares in full (a deadline after
    midnight works), HH:MM or a (h, m) tuple compares the wall clock."""
    if isinstance(until, _dt.datetime):
        t = now if isinstance(now, _dt.datetime) else _dt.datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        if (t.tzinfo is None) != (until.tzinfo is None):
            t, until = t.replace(tzinfo=None), until.replace(tzinfo=None)
        return t >= until
    return planner._hm(now) >= _until_hm(until)


def _until_hm(until):
    if isinstance(until, _dt.datetime):
        return (until.hour, until.minute)
    if isinstance(until, tuple):
        return until
    h, m = str(until).split(":")
    return (int(h), int(m))
