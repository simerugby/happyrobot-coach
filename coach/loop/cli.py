"""coach.py commands: doctor | probe | init | run --until HH:MM | lock | freeze | bench variant, each with
--world fake|live and --check (read-only: prints what it would do, writes nothing, mutates nothing). Exit 0 ok, 1 a failed
check, 2 a usage or environment refusal."""
import argparse
import datetime as _dt
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys

from .. import contracts
from . import panel as panel_mod
from . import planner, stages, wiring
from .loop import Coach, FreezeRefused, Ports, production_line

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TWIN_PROCS, TWIN_MB = 16, 225          # CONTRACT Conventions / SPIKE §3: 16 twin processes at ~225 MB
TRANSCRIPTS, TRANSCRIPT_KB = 5000, 20  # BENCHMARK-SPEC: ~5,000 conversations; ~20 KB per transcript (estimate)


def _hhmm(s):
    """--until: HH:MM (today, local wall clock) or +N[m|h] from now."""
    if re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", s or "") or re.fullmatch(r"\+\d{1,4}[mh]?", s or ""):
        return s
    raise argparse.ArgumentTypeError(f"--until takes HH:MM (00:00-23:59) or +N[m|h], got {s!r}")


def deadline(until, now=None):
    """The run's stop time as a local naive datetime."""
    now = (now or _dt.datetime.now()).replace(microsecond=0)
    if until.startswith("+"):
        n, unit = (int(until[1:-1]), until[-1]) if until[-1] in "mh" else (int(until[1:]), "m")
        return now + _dt.timedelta(minutes=n * (60 if unit == "h" else 1))
    h, m = map(int, until.split(":"))
    return now.replace(hour=h, minute=m, second=0)


def parser():
    p = argparse.ArgumentParser(prog="coach.py", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "probe", "init", "run", "lock", "freeze", "bench"):
        s = sub.add_parser(name)
        s.add_argument("--world", choices=("fake", "live"), default="fake")
        s.add_argument("--check", action="store_true", help="read-only: print the plan, write nothing")
        s.add_argument("--state", default=os.path.join(ROOT, "runs", "loop"), help="journal and prereg folder")
        s.add_argument("--tau", type=float, default=None, help="pilot pairs/min (default: measured or stub)")
        s.add_argument("--yes", action="store_true", help="confirm an outward act (live lock/freeze)")
        if name == "run":
            s.add_argument("--until", type=_hhmm, required=True)
            s.add_argument("--rounds", type=int, default=None, help="stop after N rounds (default: until --until)")
            s.add_argument("--auto-promote", action="store_true",
                           help="deploy each KEEP in our workspace (TEAM-OPS §5); off by default")
            s.add_argument("--stage", action="store_true",
                           help="the on-stage round: one round past the journal, promotion off, VERDICT label LIVE")
        if name == "bench":
            s.add_argument("what", choices=("variant",))
            s.add_argument("--bundle", required=True, help="a TRAIN bundle folder (team8-live rounds/r<n>)")
            s.add_argument("--variant", required=True, help="the handle: coach/brain/variants/<handle>/")
            s.add_argument("--vs", choices=("main", "none"), default="main", help="race main's proposer too")
            s.add_argument("--variants-dir", default=os.path.join(ROOT, "coach", "brain", "variants"))
    return p


def _say(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------ doctor
def _ram_gb():
    try:
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return ms.ullAvailPhys / 2 ** 30
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 2 ** 20
    except Exception:
        return None
    return None


def cmd_doctor(a, adapter, label):
    rows = []
    v = sys.version_info
    rows.append(("python", v >= (3, 11), f"{platform.python_version()} (need 3.11+)"))
    disk = shutil.disk_usage(ROOT).free / 2 ** 30
    need_disk = TRANSCRIPTS * TRANSCRIPT_KB / 2 ** 20
    rows.append(("disk", disk >= need_disk, f"{disk:.1f} GB free (need {need_disk:.2f} GB)"))
    ram, need_ram = _ram_gb(), TWIN_PROCS * TWIN_MB / 1024
    rows.append(("ram", None if ram is None else ram >= need_ram,
                 f"{'unknown' if ram is None else f'{ram:.1f} GB'} available (twin needs {need_ram:.1f} GB)"))
    cli = shutil.which("claude")
    rows.append(("claude cli", True if cli else None, cli or "not on PATH (twin on COACH_LLM=cli needs it)"))
    miss = [d for d in ("fake_hr", "buyers", "playbook", "probe") if not os.path.isdir(os.path.join(ROOT, "assets", d))]
    rows.append(("assets", not miss, "missing " + ", ".join(miss) if miss else "fake_hr, buyers, playbook, probe"))
    try:
        d = adapter.describe()
        rows.append(("world", True, f"{label}: mode {d.get('mode')}, engine {d.get('engine')}"))
    except Exception as e:
        rows.append(("world", False, f"{label}: {e}"))
    rows.append(v0_row(a, adapter))
    bad = 0
    for name, ok, msg in rows:
        _say(f"{name}: {'OK' if ok else ('WARN' if ok is None else 'FAIL')} {msg}")
        bad += ok is False
    return 1 if bad else 0


def v0_row(a, adapter):
    """("v0 required lines", ok, msg) from L2's prompt.v0_check on main against the world's policy. L2 lint
    waives a required line v0 already lacks (warn once), so doctor and init surface the gap instead."""
    try:
        from ..prompt import v0_check
        return ("v0 required lines", *v0_check(adapter.read_agent("main")["paragraphs"], wiring._policy(a.world)[0]))
    except wiring.WorldError as e:
        return ("v0 required lines", None, str(e))
    except Exception as e:
        return ("v0 required lines", False, repr(e))


# ------------------------------------------------------------------ probe
def cmd_probe(a, adapter, label):
    n0 = len(getattr(adapter, "calls", []))
    d = adapter.describe()
    _say(json.dumps(d, indent=1, sort_keys=True))
    snap = adapter.read_agent("main")
    _say(f"agent: slot main, {len(snap['paragraphs'])} paragraphs, prompt_hash {snap['prompt_hash'][:16]}, "
         f"model {snap['model']}")
    _say("production: " + json.dumps(adapter.production(), sort_keys=True))
    if not a.check:
        slot = adapter.make_slot("probe-scratch", "main")
        back = adapter.write_prompt(slot, snap["paragraphs"], snap["initial_message"])
        same = back["prompt_hash"] == snap["prompt_hash"]
        _say(f"write-back on scratch fork {slot}: {'identical' if same else 'CHANGED'} read-back")
        if not same:
            return 1
    calls = getattr(adapter, "calls", None)
    _say(f"mutating calls: {len(calls) - n0 if calls is not None else 'n/a'}")
    return 0


# ------------------------------------------------------------------ init
def _file_hash(path):
    with open(path, "rb") as f:
        import hashlib
        return hashlib.sha256(f.read()).hexdigest()


GUARDS = ["archetype", "revenue", "regression", "run_fail"]   # STRATEGY §4 Guards


def build_prereg(adapter, worlds, plan, policy_path=None, *, policy=None, platform_models=None):
    """The pre-registration. guard is the L5 gate's config dict (the gate ignores its other keys): the guard
    names, the per-round SELECT panel (rule, seed, max pairs, worlds per round), so the PREREG ledger line
    carries the panel seed, and the adversary probe's platform names (None: the platform's default, #26)."""
    splits = {s: sorted(w["world_id"] for w in ws) for s, ws in worlds.items()}
    sh = contracts.canonical_hash(splits)
    caps, advs = list(wiring.CAPS), list(wiring.ADVERSARY_MODELS)
    ph = contracts.canonical_hash(policy) if policy is not None else _file_hash(policy_path)
    guard = {"names": GUARDS, "panel": panel_mod.spec(panel_mod.seed_for(sh), plan["n_max"], caps, advs)}
    if platform_models is not None:
        guard["platform_models"] = dict(platform_models)
    return contracts.validate("Prereg", {
        "metric": "close",
        "guard": guard,
        "L_keep": contracts.L_KEEP, "n_max": plan["n_max"], "K": 1, "caps": caps, "adversary_models": advs,
        "splits_hash": sh, "northstars": list(adapter.describe().get("northstars", [])),
        "invariants_hash": _file_hash(os.path.join(ROOT, "assets", "playbook", "invariants.json")),
        "policy_hash": ph})


def _tau(a, sim):
    if a.tau is not None:
        return a.tau
    pilot = os.path.join(a.state, "pilot.json")
    if os.path.exists(pilot):
        with open(pilot, encoding="utf-8") as f:
            return float(json.load(f)["tau"])
    return float(sim.capacity().get("pairs_per_min", 0)) if sim is not None else 0.0


def cmd_init(a, adapter, label):
    name, ok, msg = v0_row(a, adapter)
    _say(f"{name}: {'OK' if ok else ('WARN' if ok is None else 'FAIL')} {msg}")
    if ok is False:
        _say("refused: v0 misses a required line; fix the policy or v0 before pre-registering")
        return 1
    worlds = wiring.stub_worlds() if isinstance(adapter, wiring.StubAdapter) else _lane_worlds()
    gate_sim, _ = wiring.stub_sims()
    plan = planner.plan(_tau(a, gate_sim))
    pr = build_prereg(adapter, worlds, plan, os.path.join(ROOT, "assets", "playbook", "policy.example.json"))
    h = contracts.canonical_hash(pr)
    _say(planner.format_plan(plan))
    _say(json.dumps({"prereg_hash": h, "prereg": pr}, indent=1, sort_keys=True))
    if a.check:
        return 0
    os.makedirs(a.state, exist_ok=True)
    path = os.path.join(a.state, "prereg.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        if old["prereg_hash"] != h:
            _say(f"refused: {path} already holds prereg {old['prereg_hash'][:12]}; a change is a METRIC_CHANGE")
            return 2
        return 0
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"prereg_hash": h, "prereg": pr, "plan": plan}, f, indent=1, sort_keys=True)
    try:
        ap = wiring.lanes()["append"]
        ap("PREREG", {"engine": plan["engine"], "tier": plan["tier"], "decided_by": f"gate@{git_sha()}",
                      "cost": {"claude_usd": 0.0, "hr_credits": 0.0}, "prereg": pr,
                      "production": production_line(adapter.production())})
        _say("ledger: PREREG line appended")
    except wiring.WorldError as e:
        _say(f"ledger: not appended ({e}); prereg saved to {path}")
    except Exception as e:
        _say(f"ledger: PREREG refused ({e}); prereg saved to {path}")
        return 1
    return 0


def _lane_worlds():
    """split -> [World] from the L3 bank (assets/buyers), archetype-disjoint splits."""
    try:
        from ..sim import worlds as W
    except Exception as e:
        raise wiring.WorldError(f"coach.sim (L3) does not import: {e}")
    return W.by_split(W.load_worlds())


# ------------------------------------------------------------------ run / lock / freeze
def git_sha():
    try:
        return subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=10).stdout.strip() or "nogit"
    except Exception:
        return "nogit"


def _readonly_coach(adapter, tier="A"):
    try:     # L2's hash, as run and lock journal it (freeze compares the champion slot with the journal's v0)
        from ..prompt import prompt_hash
    except Exception:  # pragma: no cover - coach.prompt exists from L2
        prompt_hash = contracts.canonical_hash
    ports = Ports(adapter=adapter, gate_sim=None, twin=None, score=None, decide=None, lock_report=None,
                  prepare=None, apply=None, prompt_hash=prompt_hash, ledger=None, worlds={},
                  prereg={}, aa={}, tier=tier)
    return Coach(ports, state_dir=None)


def _read_json(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _panel_spec(pr):
    g = pr.get("guard")
    if isinstance(g, dict) and isinstance(g.get("panel"), dict):
        return g["panel"]
    return panel_mod.spec(panel_mod.seed_for(pr["splits_hash"]), pr["n_max"], pr["caps"], pr["adversary_models"])


COMPOSER_LINE = ("round: TRAIN K=1 on the gate engine -> score -> tag (Haiku) -> drop simulator/unwinnable -> "
                 "cluster -> propose 8 cards (Opus) -> verify quotes + lint -> twin race 4->2->1 vs placebo -> "
                 "gate on the round's SELECT panel")


def promotion_line(a):
    if a.stage:
        return "promotion: off (--stage: the on-stage round runs on a bench slot; a KEEP is logged, never promoted)"
    return "promotion: " + ("on (--auto-promote: each KEEP deploys in our workspace)" if a.auto_promote
                            else "off (default; --auto-promote turns it on)")


def cmd_run(a, adapter, label):
    if a.stage and a.auto_promote:
        _say("refused: --stage runs with promotion off; drop --auto-promote")
        return 2
    until = deadline(a.until)
    _say(f"until {a.until}" + (f" ({until:%H:%M})" if a.until.startswith("+") else "") +
         " (hard stop 14:15, STRATEGY §4)")
    env = wiring.build_env(a.world, adapter)
    _say(f"ports: gate on PlatformSim(adapter, concurrency {wiring.platform_concurrency()}), on the twin in tier C; "
         f"twin {env['label']}; policy {env['policy_src']}")
    pilot_saved = _read_json(os.path.join(a.state, "pilot.json"))
    saved = _read_json(os.path.join(a.state, "prereg.json"))
    if a.check:
        gate_sim, _ = wiring.stub_sims()
        plan = planner.plan(_tau(a, gate_sim))
        _say(planner.format_plan(plan))
        src = "--tau" if a.tau is not None else ("pilot.json" if pilot_saved else "an estimate (pilot not run)")
        _say(f"pilot: tau from {src}; a run without --tau or pilot.json first times one batch of v0-vs-v0 pairs "
             f"on the platform (every cap x adversary model), which sets tier, n_max and cadence")
        pr = saved["prereg"] if saved else build_prereg(adapter, env["worlds"], plan, policy=env["policy"])
        ps, sel = _panel_spec(pr), env["worlds"].get("SELECT") or []
        first = panel_mod.Panel(sel, ps)("r1")
        _say(f"panel: {ps['rule']}, seed {ps['seed']} (PREREG guard.panel): {len(first)} of {len(sel)} SELECT "
             f"worlds x {len(pr['caps'])} caps x {len(pr['adversary_models'])} adversaries = "
             f"{len(first) * len(pr['caps']) * len(pr['adversary_models'])} scenarios <= n_max {pr['n_max']}")
        _say("aa: v0 vs v0 on the panel, each scenario once -> AABands and the AA ledger line, before any candidate")
        _say(COMPOSER_LINE)
        _say(promotion_line(a))
        if a.stage:
            _say("stage: one round past the journal's last, its VERDICT line labelled LIVE")
        return 0
    os.makedirs(a.state, exist_ok=True)
    sha = git_sha()
    prov, c0, models = None, None, None
    if saved:
        models = ((saved["prereg"].get("guard") or {}) if isinstance(saved["prereg"].get("guard"), dict)
                  else {}).get("platform_models")
    else:   # REVIEW-FINDINGS #26: the platform sees the model names first here, before the pilot
        prov = build_prereg(adapter, env["worlds"], planner.plan(planner.TIER_A_TAU), policy=env["policy"])
        p0, _ = wiring.build_ports(env, prereg=prov, aa=None, tier="A", panel=None, git_sha=sha)
        c0 = Coach(p0, state_dir=a.state)
        from ..sim import protocol
        probe_world = (env["worlds"].get("TRAIN") or env["worlds"]["SELECT"])[0]
        models = stages.adversaries(c0, adapter, probe_world, prov["caps"][0], prov["adversary_models"],
                                    protocol.variables_for)
    env["model_map"].mapping = dict(models or {})
    if models:
        _say("adversaries: " + ", ".join(f"{m} -> {v if v else 'platform default'}" for m, v in models.items()))
    if a.tau is not None:
        pil = {"tau": a.tau, "source": "--tau"}
    elif pilot_saved:
        pil = pilot_saved
    else:
        if c0 is None:
            prov = saved["prereg"]
            p0, _ = wiring.build_ports(env, prereg=prov, aa=None, tier="A", panel=None, git_sha=sha)
            c0 = Coach(p0, state_dir=a.state)
        pil = stages.pilot(c0, env["platform"], env["worlds"]["SELECT"], prov["caps"], prov["adversary_models"])
        with open(os.path.join(a.state, "pilot.json"), "w", encoding="utf-8") as f:
            json.dump(pil, f, indent=1, sort_keys=True)
        _say(f"pilot: {pil['pairs']} pairs in {pil['seconds']} s on {pil['engine']} -> tau {pil['tau']:g}/min, "
             f"cadence {json.dumps(pil['cadence'], sort_keys=True)}")
    plan = planner.plan(pil["tau"])
    _say(planner.format_plan(plan))
    if saved:
        pr, tier = saved["prereg"], (saved.get("plan") or plan)["tier"]
    else:
        pr, tier = build_prereg(adapter, env["worlds"], plan, policy=env["policy"], platform_models=models), \
            plan["tier"]
    ps = _panel_spec(pr)
    pnl = panel_mod.Panel(env["worlds"]["SELECT"], ps)
    ports, _ = wiring.build_ports(env, prereg=pr, aa=None, tier=tier, panel=pnl, git_sha=sha)
    cap = planner.plan(saved["plan"]["tau"]) if saved and saved.get("plan") else plan   # the tier in force
    coach = Coach(ports, state_dir=a.state, auto_promote=a.auto_promote and not a.stage,
                  budget_usd=planner.DAY_CAP_USD, iter_usd=cap["cost"]["usd_per_iteration"],
                  max_decisions=cap["decision_cap"], label="LIVE" if a.stage else None)
    _say(promotion_line(a))
    if not saved:
        h = contracts.canonical_hash(pr)
        coach._led("stage/PREREG", "PREREG", prereg=pr, production=production_line(adapter.production()))
        with open(os.path.join(a.state, "prereg.json"), "w", encoding="utf-8") as f:
            json.dump({"prereg_hash": h, "prereg": pr, "plan": plan}, f, indent=1, sort_keys=True)
        _say(f"prereg: {h[:12]} saved; PREREG ledger line carries panel seed {ps['seed']}")
    coach.setup()
    ports.aa = stages.aa(coach, ports.gate_sim, pnl("aa"), env["gate"].aa_bands,
                         sanity=getattr(env["gate"], "aa_sanity", None))
    _say(f"aa: q95_net {json.dumps({k: round(v, 3) for k, v in ports.aa['q95_net'].items()}, sort_keys=True)}, "
         f"rho {ports.aa['rho']:.3f}, {ports.aa['pairs']} pairs; v0 invariant hits 0, A/A sanity ok")
    install_stop(coach)
    rounds = a.rounds
    if a.stage:
        rounds = coach.rounds_done() + 1
        _say(f"stage: round {rounds} (rounds 1-{rounds - 1} replay from the journal), VERDICT label LIVE")
    res = coach.run(until=until, max_rounds=rounds)
    for v in coach.verdicts:
        _say(f"verdict: {v['decision']} reason={v['reason']} k={v['k']} m={v['m']} L={v['L']:.2f} "
             f"pairs={v['pairs']}")
    _say(f"run: {res['rounds']} rounds, champion {res['champion']}, stopped {res['stopped']}"
         f"{' (' + str(res['stop_reason']) + ')' if res['stop_reason'] else ''}")
    _say(f"spend: ${res['spent_usd']:.2f} of the ${planner.DAY_CAP_USD:.2f} day cap; {len(coach.verdicts)} of "
         f"{cap['decision_cap']} decisions; transcripts: {env['transcripts'].written} written to "
         f"{env['transcripts'].dir}" + (f", {env['transcripts'].errors} FAILED" if env['transcripts'].errors else ""))
    cov = res.get("select_coverage")
    if cov:
        _say(f"select coverage: {cov['worlds_seen']}/{cov['worlds_total']} worlds ({100 * cov['share']:.0f}%), "
             f"{cov['worlds_per_round']} per round, seed {cov['seed']}")
    return 0


def _lock_coach(a, adapter):
    env = wiring.build_env(a.world, adapter)
    saved = _read_json(os.path.join(a.state, "prereg.json"))
    if not saved:
        raise wiring.WorldError(f"lock needs a pre-registered run in {a.state} (prereg.json): run `run` first")
    pr = saved["prereg"]
    pnl = panel_mod.Panel(env["worlds"]["SELECT"], _panel_spec(pr))
    ports, _ = wiring.build_ports(env, prereg=pr, aa=None, tier=(saved.get("plan") or {}).get("tier", "A"),
                                  panel=pnl, git_sha=git_sha())
    coach = Coach(ports, state_dir=a.state)
    aa = coach.journal.get(stages.AA_KEY)
    if not aa:
        raise wiring.WorldError("lock needs the run's A/A (journal stage/aa): run `run` first")
    ports.aa = aa["aa"]
    return coach


def cmd_lock(a, adapter, label):
    used = _peek_lock_uses(a.state)
    _say(f"LOCK uses: {used} of 2; ship rule: point estimate > 0 ships, significance only if the CI excludes 0, "
         f"else LOCK the previous champion")
    if a.check:
        _say("lock: replays the run from the journal, picks on the twin over SELECT + OOD (min of mean and "
             "worst-archetype lift, shorter prompt on ties), then runs the pick against v0 on LOCK at K=3")
        return 0
    if a.world == "live" and not a.yes:
        _say("refused: LOCK is a human act on the holdout; re-run with --yes")
        return 2
    coach = _lock_coach(a, adapter)
    res = coach.replay()
    _say(f"replay: {res['rounds']} rounds, champion {coach.champion['id']}, {len(coach.history)} KEEPs")
    if not coach.history:
        _say("lock: no KEEP in the run; v0 stays and no LOCK use is spent")
        return 0
    pick = coach.final_pick()
    _say("final pick: " + pick["id"] + " " + json.dumps(pick["ranked"], sort_keys=True))
    order = [c["id"] for c in coach.history]
    i = order.index(pick["id"]) if pick["id"] in order else len(order) - 1
    champ, previous = coach.history[i], (coach.history[i - 1] if i > 0 else None)
    out = coach.lock(champ, previous=previous)
    for u in out["uses"]:
        _say(f"LOCK {u['id']}: lift {u['lift_pp']:+.1f} pp, CI {u.get('ci')}, n {u.get('n')}, ship {u['ship']}, "
             f"significant {u['significant']}")
    _say(f"lock: ships {out['ship']}{' (significant)' if out['significant'] else ''}")
    return 0


def _peek_lock_uses(state):
    path = os.path.join(state, "journal.jsonl")
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip() and json.loads(line)["k"].startswith("lock/use/"))


def cmd_freeze(a, adapter, label):
    """Promotes the champion slot only once LOCK has sealed its shipped prompt there, and only while the slot
    still holds that prompt (REVIEW-FINDINGS #3 #11); otherwise refuses with exit 2."""
    from .journal import Journal
    path = os.path.join(a.state, "journal.jsonl")
    if a.check:
        c = _readonly_coach(adapter)
        if os.path.exists(path):
            c.journal = Journal(path)     # reads only: a Journal writes on put(), never on load
        c.freeze(check=True, out=_say, require_lock=True)
        return 0
    if a.world == "live" and not a.yes:
        _say("refused: freeze changes production; re-run with --yes")
        return 2
    ledger = wiring.lanes()["append"]
    c = _readonly_coach(adapter)
    c.ports.ledger, c.ports.git_sha = ledger, git_sha()
    c.journal = Journal(path)
    try:
        c.freeze(check=False, out=_say, require_lock=True)
    except FreezeRefused as e:
        _say(f"refused: {e}")
        return 2
    return 0


def install_stop(coach):
    """SIGINT/SIGTERM/SIGBREAK become a cooperative stop: the loop drains to its next safe point (journal)."""
    for sig in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, sig):
            try:
                signal.signal(getattr(signal, sig), lambda s, f, n=sig: coach.request_stop(n))
            except (ValueError, OSError):
                pass


def cmd_bench(a, adapter, label):
    """bench variant (GENERATOR card): the variant against main's proposer on one TRAIN bundle, one line."""
    from . import variants as B
    if a.world == "live":
        _say("refused: bench runs on TRAIN bundles and the fake world only, never --world live")
        return 2
    try:
        bundle, src = B.load_bundle(a.bundle), B.variant_dir(a.variants_dir, a.variant)
    except B.BenchError as e:
        _say(f"refused: {e}")
        return 2
    newer = B.stale(a.bundle, bundle)
    if newer:
        _say(f"REBASE: champion changed ({newer} holds a newer champion than {bundle.get('round')}); rebase, re-run")
        return 1
    if a.check:
        _say(f"bench --check: would run {src} on {len(bundle['records'])} TRAIN records of {bundle.get('round')} "
             f"({B.VARIANT_WALL_S} s cap), then race it{' and main' if a.vs == 'main' else ''} on the twin")
        return 0
    env = wiring.build_env(a.world, adapter)
    pr = build_prereg(adapter, env["worlds"], planner.plan(planner.TIER_A_TAU), policy=env["policy"])
    line, rc = B.compare(a.variant, bundle, lambda propose: wiring.make_composer(env, pr, env["twin"], propose),
                         src, vs_main=a.vs == "main")
    _say(line)
    return rc


CMDS = {"doctor": cmd_doctor, "probe": cmd_probe, "init": cmd_init, "run": cmd_run, "lock": cmd_lock,
        "freeze": cmd_freeze, "bench": cmd_bench}


def main(argv=None):
    try:
        a = parser().parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    try:
        adapter, label = wiring.build_adapter(a.world)
    except wiring.WorldError as e:
        _say(f"world: {a.world} refused: {e}")
        return 2
    _say(f"world: {label}")
    if a.check:
        _say("check: no writes")
    try:
        return CMDS[a.cmd](a, adapter, label)
    except wiring.WorldError as e:
        _say(f"refused: {e}")
        return 2
    except KeyboardInterrupt:
        _say("interrupted before the loop started; nothing to resume")
        return 130
