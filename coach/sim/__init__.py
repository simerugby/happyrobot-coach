"""L3 sim: worlds, the twin (local buyer replica with its reservation in code) and the platform simulator.

Simulator interface (CONTRACT.md): name, run(reqs, on_done), replay(rec, pivot_i, arm, n), capacity().
"""
from . import protocol, worlds
from .platform import PlatformSim, compile_scenario
from .twin import TwinSim, converse, twin_conversation_fn

__all__ = ["TwinSim", "PlatformSim", "compile_scenario", "twin_conversation_fn", "converse", "worlds", "protocol"]
