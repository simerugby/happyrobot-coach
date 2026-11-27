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
# Named stop reasons (run()["stop_reason"]); a requested stop carries its signal name (SIGTERM, ...).
STOP_TIME_BOX, STOP_MAX_ROUNDS, STOP_DECISION_CAP, STOP_BUDGET = "time_box", "max_rounds", "decision_cap", "budget"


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


class _Halt(Exception):
    """A requested stop reached a safe point."""


def production_line(prod):
    """adapter.production() as the ledger and feed carry it: {main_id, pct, experiment_active}."""
    pct = next((t.get("pct") for t in prod.get("traffic", []) if t.get("id") == prod.get("main_id")), 0)
    return {"main_id": prod["main_id"], "pct": pct, "experiment_active": bool(prod.get("experiment_active"))}


def words(paragraphs):
    return len(" ".join(contracts.text_leaves(paragraphs)).split())


def rank_pick(cands):
    """STRATEGY §4 Final pick: max of min(mean lift, worst-archetype lift); ties go to the shorter prompt."""
    return max(cands, key=lambda c: (min(c["mean_lift"], c["worst_lift"]), -c["words"]))["id"]


def make_bundle(cards, champion_paragraphs, apply):
    ids, p = [c["card_id"] for c in cards], champion_paragraphs
    for c in cards:
        p = apply(p, c["op"])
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
        self.attempts = 0      # final main-gate verdicts so far: the day-wide false-keep bound's union count
        self._stop = False
        self._spec = None
        self._ready = False
        self.replay_only = False   # True: rebuild state from the journal (lock); never start a speculation

    # ------------------------------------------------------------ plumbing
    def request_stop(self, reason="stop"):
        """Cooperative stop (SIGTERM, SIGINT, STOP flag): the loop drains to the next safe point."""
        self._stop, self.stop_reason = True, reason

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

    def _sequential(self, gid, champ_arm, cand_arm, *, sim, engine, worlds=None, n_max=None):
        """Pairs in batches until the gate decides -> (verdict, hr credits, candidate rates).
        No KEEP before every scenario ran once. At most n_max pairs are scheduled (each env-error pair's one
        re-queue rides on its slot), so an outage that fails every run cannot spin the gate forever."""
        pr = self.ports.prereg
        if worlds is None:
            worlds = self.ports.panel(gid) if self.ports.panel else self.ports.worlds["SELECT"]
        caps, advs = pr["caps"], pr["adversary_models"]
        n_max = n_max or pr["n_max"]
        n_sc = scheduler.n_scenarios(worlds, caps, advs)
        runner = PairRunner(sim, self.ports.score, sleep=self.ports.sleep, should_stop=lambda: self._stop,
                            on_env=lambda ev: self._env(gid, ev))
        reg = (self.journal.once(f"{gid}/reg", lambda: list(self.ports.regressions(champ_arm, cand_arm)))
               if self.ports.regressions else [])
        pairs, pending, next_idx, dropped, credits, b = [], [], 0, 0, 0.0, 0
        size = self._batch_pairs(sim)
        while True:
            key = f"{gid}/b{b}"
            res = self.journal.get(key)
            if res is None:
                if self._stop:
                    raise _Halt()
                fresh = max(0, min(size - len(pending), n_max - next_idx))
                specs = pending + scheduler.schedule(worlds, caps, advs, fresh, start=next_idx)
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
                                                 "credits": cr})
            if res is not None:
                pairs += res["pairs"]
                pending, next_idx = res["requeue"], res["next_idx"]
                dropped += res["dropped"]
                credits += res["credits"]
                b += 1
            covered = next_idx >= n_sc and not pending
            v = self.ports.decide(pairs, self.ports.aa, pr, reg, n_max)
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

    def _join_speculation(self):
        if self._spec:
            self._spec[2].join()
            spec, self._spec = self._spec, None
            return spec
        return None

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
        return self.journal.once(key, lambda: self.ports.prepare(champ, ctx))

    # ------------------------------------------------------------ the loop
    def spent_usd(self):
        """Claude spend so far: every journaled prepare, discarded speculations included."""
        return round(sum(float((self.journal.get(k) or {}).get("cost_usd") or 0.0)
                         for k in self.journal.keys("prep/")), 6)

    def _cap_reason(self):
        if self.max_decisions is not None and self.attempts >= self.max_decisions:
            return STOP_DECISION_CAP
        if self.budget_usd is not None and self.spent_usd() + self.iter_usd > self.budget_usd + 1e-9:
            return STOP_BUDGET
        return None

    def run(self, until=None, max_rounds=None):
        """Rounds until a named stop: `until` (HH:MM or datetime), max_rounds, the decision or budget cap, or a
        requested stop. An empty queue never ends the run: the next round re-reads TRAIN and moves to the
        next mode."""
        if until is None and max_rounds is None:
            raise ValueError("run() needs until or max_rounds: it stops only at the time box or a named stop")
        self.setup()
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
        except _Halt:
            self.stopped = True
        finally:
            self._join_speculation()
            self.gate_live = None
        if self._stop:
            self.stopped = True
        else:
            self.stop_reason = reason
        cov = getattr(self.ports.panel, "coverage", None)
        return {"rounds": n - 1, "champion": self.champion["id"], "verdicts": len(self.verdicts),
                "stopped": self.stopped, "stop_reason": self.stop_reason, "counters": dict(self.counters),
                "spent_usd": self.spent_usd(), "select_coverage": cov() if cov else None}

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
            self._empty_round(prep)
            return False
        due = planner.bundle_due(self.ports.tier, self.streak["inconclusive"], self.journal.get(f"r{n}/now"),
                                 self.streak["keeps"])
        if due and len(finalists) >= 2:
            card = make_bundle(finalists[:BUNDLE_SIZE], self.champion["paragraphs"], self.ports.apply)
        else:
            card = finalists[0]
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
        else:
            self.streak["no_keep"] += 1
            if self.streak["no_keep"] >= NO_KEEP_MODE_SWITCH and card["mode"] not in self.skip_modes:
                self.skip_modes.append(card["mode"])
        if d == "ROLLBACK" and card.get("bundle_of"):
            self.bisect([c for c in finalists[:BUNDLE_SIZE]], f"r{n}")
        return True

    def _empty_round(self, prep):
        """READINESS risk 3: an empty queue moves on instead of ending the run. The next round re-reads TRAIN
        (fresh conversations) and skips this round's top mode; once every mode is skipped, all come back."""
        self.streak["empty"] += 1
        self.train_epoch += 1
        modes = (prep.get("train") or {}).get("modes") or []
        if modes:
            if modes[0] not in self.skip_modes:
                self.skip_modes.append(modes[0])
        elif self.skip_modes:
            self.skip_modes = []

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
            if self.auto_promote:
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
            p = self.champion["paragraphs"]
            for c in sub:
                p = self.ports.apply(p, c["op"])
            return p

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
        return {"uses": uses, "ship": shipped["id"] if shipped else "v0",
                "significant": bool(shipped and shipped["significant"])}

    # ------------------------------------------------------------ freeze
    def freeze(self, check=False, out=print):
        """Production to 100% champion, no experiment; prints production() either way."""
        import json
        ad = self.ports.adapter
        if check:
            prod = ad.production()
            out(f"freeze --check: would put 100% on the champion ({self.champion['id'] if self.champion else 'current'})"
                ", experiment off")
            out("production: " + json.dumps(prod, sort_keys=True))
            return {"production": prod, "action": "none"}
        # no setup(): it writes v0 into the champion slot, and freeze must promote what that slot holds
        slot = self.champion["slot"] if self.champion else self._slot(SLOT_CHAMPION)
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
