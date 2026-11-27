"""World construction for coach.py: `--world fake|live` -> adapter (+ simulators and Ports for run/lock).

fake: the L1 adapter on assets.fake_hr when coach.hr is merged; COACH_FAKE_IMPL=stub (or an unmerged
      coach.hr) uses coach.stubs instead, and the `world:` line says which.
live: the L1 adapter on RestTransport; needs HAPPYROBOT_API_KEY (read from the environment only).
The other lanes are imported here, lazily, by the names CONTRACT.md freezes; a missing one is reported
by name and nothing runs.
"""
import importlib
import os

from .. import contracts
from ..stubs import StubAdapter, StubSimulator

CLUSTERS = {"us": "https://platform.happyrobot.ai/api/v2"}  # assets/probe/probe.py CLUSTERS; eu read from there


class WorldError(Exception):
    """The world cannot be built; the message says what to do. coach.py exits 2."""


def stub_worlds():
    """Synthetic archetype-disjoint worlds for the stub world (L3 loads the real bank from assets/buyers)."""
    out = {}
    for split, archs in (("TRAIN", ("prober", "walker")), ("SELECT", ("haggler", "stall")),
                         ("LOCK", ("haggler", "stall")), ("OOD", ("ghost",))):
        ws = []
        for a in archs:
            for i in range(3):
                w = contracts.example("World")
                w.update(world_id=f"{split.lower()}-{a}-{i}", split=split, archetype=a)
                ws.append(w)
        out[split] = ws
    return out


def _hr():
    try:
        return importlib.import_module("coach.hr")
    except ImportError as e:  # pragma: no cover - coach.hr exists from L0
        raise WorldError(f"coach.hr does not import: {e}")


def build_adapter(world):
    """-> (adapter, label)."""
    if world == "fake":
        impl = os.environ.get("COACH_FAKE_IMPL", "hr")
        hr = _hr() if impl == "hr" else None
        if hr is not None and hasattr(hr, "detect") and hasattr(hr, "FakeTransport"):
            try:
                return hr.detect(hr.FakeTransport()), "fake (coach.hr on assets.fake_hr)"
            except Exception as e:
                raise WorldError(f"coach.hr fake adapter failed ({e!r}); COACH_FAKE_IMPL=stub uses coach.stubs")
        why = "COACH_FAKE_IMPL=stub" if impl == "stub" else "coach.hr not merged"
        return StubAdapter(), f"fake (coach.stubs.StubAdapter: {why})"
    if world == "live":
        if not os.environ.get("HAPPYROBOT_API_KEY"):
            raise WorldError("--world live needs HAPPYROBOT_API_KEY in the environment (never on the command line)")
        hr = _hr()
        if not (hasattr(hr, "detect") and hasattr(hr, "RestTransport")):
            raise WorldError("--world live needs coach.hr (L1) merged: detect, RestTransport")
        base = os.environ.get("HAPPYROBOT_BASE_URL", CLUSTERS["us"])
        return hr.detect(hr.RestTransport(base)), f"live ({base})"
    raise WorldError(f"unknown world {world!r}: fake or live")


LANES = {"coach.gate": ("decide", "lock_report", "robust_pick"), "coach.score": ("score",),
         "coach.prompt": ("apply", "prompt_hash"), "coach.sim": ("TwinSim", "PlatformSim"),
         "coach.ledger": ("append",)}


def lanes():
    """The merged lanes' functions by CONTRACT name, or WorldError naming every missing one."""
    got, missing = {}, []
    for mod, names in LANES.items():
        try:
            m = importlib.import_module(mod)
        except Exception:  # not merged, or mid-edit in a shared tree: either way not usable
            missing += [f"{mod}.{n}" for n in names]
            continue
        for n in names:
            if hasattr(m, n):
                got[n] = getattr(m, n)
            else:
                missing.append(f"{mod}.{n}")
    if missing:
        raise WorldError("lanes not merged yet: " + ", ".join(missing))
    return got


def stub_sims(seed=0):
    return (StubSimulator(seed=seed, name="platform", concurrency=8),
            StubSimulator(seed=seed + 1, name="twin", concurrency=16))
