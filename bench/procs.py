"""Alias of coach/procs.py (the host-wide claude process cap lives in the coach package, which never imports bench)."""
import sys

from coach import procs as _procs

sys.modules[__name__] = _procs
