"""READINESS risk 2: the tagger on the claude CLI. Live part (COACH_LIVE=1, COACH_LLM=cli; never in the check):
tag the 3 lost calls in data/b14r1_lost.json with at most 6 model calls (3 plus at most 1 retry each) and write
the replies to data/b14r1_tag_replies.json. Offline part: those recorded replies validate through tag()."""
import json
import os
import pathlib
import unittest

from coach import contracts, llm
from coach.brain import tag, tagger
from coach.stubs import StubLLM
from tests.brain import fixtures as F

DATA = pathlib.Path(__file__).resolve().parent / "data"
CALLS = DATA / "b14r1_lost.json"
REPLIES = DATA / "b14r1_tag_replies.json"


def lost():
    return [c["record"] for c in json.loads(CALLS.read_text(encoding="utf-8"))["calls"]]


@unittest.skipUnless(os.environ.get("COACH_LIVE") == "1" and os.environ.get("COACH_LLM") == "cli",
                     "live: COACH_LIVE=1 COACH_LLM=cli")
class TaggerCliLive(unittest.TestCase):
    def test_three_real_lost_calls_tag_on_the_cli(self):
        recs = lost()
        self.assertEqual(len(recs), 3)
        seen = []

        def fn(*a, **kw):
            r = llm.complete(*a, **kw)
            seen.append({"req_id": a[2][0]["content"].split('req_id="', 1)[1].split('"', 1)[0],
                         "text": r["text"], "usage": r["usage"], "effort": kw.get("effort"),
                         "max_tokens": kw.get("max_tokens")})
            return r
        log = []
        tags = tag(recs, F.TAXONOMY, llm_fn=fn, log=log, workers=3)
        REPLIES.write_text(json.dumps({"replies": seen, "log": log}, indent=1, ensure_ascii=False),
                           encoding="utf-8")
        self.assertEqual([e for e in log if e["event"] in ("llm_error", "unreadable")], [])
        self.assertEqual(len(tags), 3)
        for t in tags:
            contracts.validate("Tag", t)


@unittest.skipUnless(REPLIES.exists(), "no recorded CLI replies yet")
class TaggerCliRecorded(unittest.TestCase):
    def test_recorded_cli_replies_validate_and_stay_compact(self):
        rec = json.loads(REPLIES.read_text(encoding="utf-8"))
        by_id = {r["req_id"]: r["text"] for r in rec["replies"]}
        self.assertTrue(all(r["effort"] == tagger.EFFORT for r in rec["replies"]))
        self.assertTrue(all(2 * r["usage"]["out"] <= tagger.MAX_TOKENS for r in rec["replies"]))  # the cap rule

        def fn(req):
            return by_id[req["messages"][0]["content"].split('req_id="', 1)[1].split('"', 1)[0]]
        tags = tag(lost(), F.TAXONOMY, llm_fn=StubLLM(fn=fn).complete)
        self.assertEqual(len(tags), 3)
        for t in tags:
            self.assertLessEqual(len(t["note"].split()), 12)
            self.assertLessEqual(len(t["quote"].split()), 15)


if __name__ == "__main__":
    unittest.main()
