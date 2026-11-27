"""coach.brain (L6): tagger, clusterer, proposer, packer. Interfaces: CONTRACT.md "Brain (L6)"."""
from coach.brain.clusterer import cluster
from coach.brain.packer import make_windows, pack
from coach.brain.proposer import injection_errors, propose, verify_quotes
from coach.brain.system import archetype_map
from coach.brain.tagger import tag

__all__ = ["tag", "cluster", "propose", "verify_quotes", "pack", "make_windows", "injection_errors",
           "archetype_map"]
