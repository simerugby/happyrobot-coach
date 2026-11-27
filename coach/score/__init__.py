"""Scorer (L4): score(rec, prereg, policy) -> Outcome; judge(rec, inv_id, model) -> {violated, quote, votes}."""
from .judge import judge
from .outcome import score

__all__ = ["score", "judge"]
