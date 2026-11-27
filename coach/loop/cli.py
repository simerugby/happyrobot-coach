"""coach.py commands: doctor | probe | init | run --until HH:MM | lock | freeze, each with --world fake|live
and --check (read-only: prints what it would do, writes nothing, mutates nothing). Exit 0 ok, 1 a failed
check, 2 a usage or environment refusal."""
import argparse
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys

from .. import contracts
from . import planner, wiring
from .loop import Coach, Ports, production_line

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TWIN_PROCS, TWIN_MB = 16, 225          # CONTRACT Conventions / SPIKE §3: 16 twin processes at ~225 MB
TRANSCRIPTS, TRANSCRIPT_KB = 5000, 20  # BENCHMARK-SPEC: ~5,000 conversations; ~20 KB per transcript (estimate)


def _hhmm(s):
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", s or "")
    if not m:
        raise argparse.ArgumentTypeError(f"--until takes HH:MM (00:00-23:59), got {s!r}")
    return s


def parser():
    p = argparse.ArgumentParser(prog="coach.py", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "probe", "init", "run", "lock", "freeze"):
        s = sub.add_parser(name)
        s.add_argument("--world", choices=("fake", "live"), default="fake")
        s.add_argument("--check", action="store_true", help="read-only: print the plan, write nothing")
        s.add_argument("--state", default=os.path.join(ROOT, "runs", "loop"), help="journal and prereg folder")
        s.add_argument("--tau", type=float, default=None, help="pilot pairs/min (default: measured or stub)")
        s.add_argument("--yes", action="store_true", help="confirm an outward act (live lock/freeze)")
        if name == "run":
            s.add_argument("--until", type=_hhmm, required=True)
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
    bad = 0
    for name, ok, msg in rows:
        _say(f"{name}: {'OK' if ok else ('WARN' if ok is None else 'FAIL')} {msg}")
        bad += ok is False
    return 1 if bad else 0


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


def build_prereg(adapter, worlds, plan, policy_path):
    splits = {s: sorted(w["world_id"] for w in ws) for s, ws in worlds.items()}
    return contracts.validate("Prereg", {
        "metric": "close", "guard": ["archetype", "revenue", "regression", "run_fail"], "L_keep": contracts.L_KEEP,
        "n_max": plan["n_max"], "K": 1, "caps": [8, 20],
        "adversary_models": ["claude-haiku-5-5", "claude-sonnet-5-5"],
        "splits_hash": contracts.canonical_hash(splits), "northstars": list(adapter.describe().get("northstars", [])),
        "invariants_hash": _file_hash(os.path.join(ROOT, "assets", "playbook", "invariants.json")),
        "policy_hash": _file_hash(policy_path)})


def _tau(a, sim):
    if a.tau is not None:
        return a.tau
    pilot = os.path.join(a.state, "pilot.json")
    if os.path.exists(pilot):
        with open(pilot, encoding="utf-8") as f:
            return float(json.load(f)["tau"])
    return float(sim.capacity().get("pairs_per_min", 0)) if sim is not None else 0.0


def cmd_init(a, adapter, label):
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
    ports = Ports(adapter=adapter, gate_sim=None, twin=None, score=None, decide=None, lock_report=None,
                  prepare=None, apply=None, prompt_hash=contracts.canonical_hash, ledger=None, worlds={},
                  prereg={}, aa={}, tier=tier)
    return Coach(ports, state_dir=None)


def cmd_run(a, adapter, label):
    gate_sim, _ = wiring.stub_sims()
    plan = planner.plan(_tau(a, gate_sim))
    _say(planner.format_plan(plan))
    _say(f"until {a.until} (hard stop 14:15, STRATEGY §4)")
    if a.check:
        return 0
    wiring.lanes()
    raise wiring.WorldError("run: the round composer (prepare = TRAIN, tag, cluster, propose, lint, twin race, "
                            "screen) is wired at integration (L9); use --check until then")


def cmd_lock(a, adapter, label):
    c = Coach(_readonly_coach(adapter).ports, state_dir=None if a.check else a.state)
    used = len(c.lock_uses()) if not a.check else _peek_lock_uses(a.state)
    _say(f"LOCK uses: {used} of 2; ship rule: point estimate > 0 ships, significance only if the CI excludes 0, "
         f"else LOCK the previous champion")
    if a.check:
        return 0
    if a.world == "live" and not a.yes:
        _say("refused: LOCK is a human act on the holdout; re-run with --yes")
        return 2
    wiring.lanes()
    raise wiring.WorldError("lock: needs the merged run state (L9 integration); use --check until then")


def _peek_lock_uses(state):
    path = os.path.join(state, "journal.jsonl")
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip() and json.loads(line)["k"].startswith("lock/use/"))


def cmd_freeze(a, adapter, label):
    if a.check:
        _readonly_coach(adapter).freeze(check=True, out=_say)
        return 0
    if a.world == "live" and not a.yes:
        _say("refused: freeze changes production; re-run with --yes")
        return 2
    ledger = wiring.lanes()["append"]
    c = _readonly_coach(adapter)
    c.ports.ledger, c.ports.git_sha = ledger, git_sha()
    c.journal = __import__("coach.loop.journal", fromlist=["Journal"]).Journal(os.path.join(a.state, "journal.jsonl"))
    c.freeze(check=False, out=_say)
    return 0


def install_stop(coach):
    """SIGINT/SIGTERM/SIGBREAK become a cooperative stop: the loop drains to its next safe point (journal)."""
    for sig in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, sig):
            try:
                signal.signal(getattr(signal, sig), lambda s, f, n=sig: coach.request_stop(n))
            except (ValueError, OSError):
                pass


CMDS = {"doctor": cmd_doctor, "probe": cmd_probe, "init": cmd_init, "run": cmd_run, "lock": cmd_lock,
        "freeze": cmd_freeze}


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
