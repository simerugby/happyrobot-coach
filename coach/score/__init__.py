"""Scorer (L4): score(rec, prereg, policy) -> Outcome; judge(rec, inv_id, model) -> {violated, quote, votes};
judge_record(rec, ...) -> {violations, unknown, quotes} over judged_invariants()."""
from .judge import judge, judge_record, judged_invariants
from .outcome import score

__all__ = ["score", "judge", "judge_record", "judged_invariants"]
