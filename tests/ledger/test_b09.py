"""B09 + D13 bindings: cites resolve to a transcript turn with its speaker role, rollbacks and LOCK in the
dashboard feed, ROLLBACK lines decided by their own decided_by, Madrid display times, pinned regression cases."""
import copy
import json
import pathlib
import shutil
import tempfile
import unittest

from coach import contracts as C
from coach.ledger import LedgerError, append, changelog, dashboard_data, read
from coach.ledger import cites, render, sample


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="l8-b09-"))
        self.path = self.tmp / "ledger.jsonl"
        self.recs = sample.build(self.path)
        self.data = dashboard_data(self.path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def all_cited(self):
        return [(r["seq"], r["candidate_id"], q) for r in self.recs for q in (r.get("card") or {}).get("cited", [])]


class Cites(Base):
    def test_sample_writes_a_valid_transcript_per_cited_run(self):
        tdir = cites.transcripts_dir(self.path)
        for _, _, q in self.all_cited():
            rec = json.loads(cites.transcript_path(tdir, q["req_id"]).read_text(encoding="utf-8"))
            self.assertEqual(C.errors("RunRecord", rec), [], q["req_id"])

    def test_every_sample_cite_resolves_to_its_turn_with_a_role(self):
        res = cites.resolve(self.recs, cites.transcripts_dir(self.path))
        self.assertEqual(len(res), len(self.all_cited()))
        for r, (seq, cid, q) in zip(res, self.all_cited()):
            self.assertEqual((r["seq"], r["candidate_id"], r["req_id"], r["i"], r["quote"]),
                             (seq, cid, q["req_id"], q["i"], q["quote"]))
            self.assertEqual(r["status"], "ok", r)
            self.assertIn(r["role"], C.ROLES)
        self.assertEqual(cites.summary(res), {"cited": len(res), "resolved": len(res)})

    def test_unresolved_cites_are_named(self):
        tdir = self.tmp / "t2"
        q0 = {"req_id": "r-x", "i": 2, "quote": "I can do two thousand flat.", "archetype": "haggler"}
        cites.save({"req_id": "r-x", "status": "ok", "ended_by": "buyer_walk", "t0": "2026-11-28T10:00:00Z",
                    "t1": "2026-11-28T10:01:00Z", "turns": [
                        {"i": 0, "role": "agent", "text": "Hi, calling about the Dallas load.", "tool_calls": []},
                        {"i": 1, "role": "buyer", "text": "What's the rate?", "tool_calls": []},
                        {"i": 2, "role": "agent", "text": "Well, I can do two thousand flat. Deal?", "tool_calls": []}]},
                   tdir)
        planted = [q0, dict(q0, quote="I can do three thousand flat."), dict(q0, i=1), dict(q0, i=9),
                   dict(q0, req_id="r-missing")]
        recs = [{"seq": 0, "kind": "CANDIDATE", "candidate_id": "cx", "card": {"cited": planted}}]
        got = [(r["status"], r["role"]) for r in cites.resolve(recs, tdir)]
        self.assertEqual(got, [("ok", "agent"), ("not_verbatim", "agent"), ("not_verbatim", "buyer"),
                               ("no_turn", None), ("no_transcript", None)])
        (tdir / "r-bad.json").write_text("{not json", encoding="utf-8")
        bad = cites.resolve([{"seq": 0, "kind": "CANDIDATE", "candidate_id": "cx",
                              "card": {"cited": [dict(q0, req_id="r-bad")]}}], tdir)
        self.assertEqual(bad[0]["status"], "bad_transcript")

    def test_a_req_id_with_colons_round_trips(self):
        rid = "train-1134f6cf:frt-tr-23:0:1134f6cf20a5"  # the rehearsal's ids: ':' is not a Windows file name char
        tdir = self.tmp / "t3"
        p = cites.save({"req_id": rid, "status": "ok", "ended_by": "cap", "t0": "2026-11-28T10:00:00Z",
                        "t1": "2026-11-28T10:01:00Z",
                        "turns": [{"i": 0, "role": "agent", "text": "So that's the lane, any questions?",
                                   "tool_calls": []}]}, tdir)
        self.assertEqual(p.parent, tdir)
        self.assertNotIn(":", p.name)
        self.assertEqual([x.name for x in tdir.iterdir()], [p.name])
        recs = [{"seq": 0, "kind": "CANDIDATE", "candidate_id": "cx",
                 "card": {"cited": [{"req_id": rid, "i": 0, "quote": "So that's the lane", "archetype": "a"}]}}]
        self.assertEqual(cites.resolve(recs, tdir)[0]["status"], "ok")

    def test_save_refuses_a_record_that_is_not_a_run_record(self):
        with self.assertRaises(C.ContractError):
            cites.save({"req_id": "r1", "turns": "nope"}, self.tmp / "t4")

    def test_dashboard_changes_carry_resolved_cites(self):
        by_id = {c["id"]: c for c in self.data["changes"]}
        for seq, cid, q in self.all_cited():
            got = [x for x in by_id[cid]["cites"] if (x["req_id"], x["i"]) == (q["req_id"], q["i"])]
            self.assertEqual(len(got), 1)
            self.assertEqual((got[0]["quote"], got[0]["archetype"], got[0]["status"]), (q["quote"], q["archetype"], "ok"))
            self.assertIn(got[0]["role"], C.ROLES)
        n = len(self.all_cited())
        self.assertEqual(self.data["cites"], {"cited": n, "resolved": n})

    def test_without_transcripts_the_feed_says_unresolved(self):
        shutil.rmtree(cites.transcripts_dir(self.path))
        d = dashboard_data(self.path)
        self.assertEqual(d["cites"], {"cited": len(self.all_cited()), "resolved": 0})
        self.assertTrue(all(x["status"] == "no_transcript" and x["role"] is None
                            for c in d["changes"] for x in c["cites"]))


class RollbacksAndLock(Base):
    def test_every_rollback_is_in_the_feed_with_its_own_line(self):
        want = {}
        for r in self.recs:
            if r["kind"] == "ROLLBACK":
                want[r["candidate_id"]] = ("production", r)
            elif r["kind"] == "VERDICT" and r.get("decision") == "ROLLED_BACK":
                want[r["candidate_id"]] = ("gate", r)
        self.assertEqual({"c04", "c08", "c09"}, set(want))
        got = {x["candidate_id"]: x for x in self.data["rollbacks"]}
        self.assertEqual(set(got), set(want))
        for cid, (where, r) in want.items():
            x = got[cid]
            reason = r["reason"] if r["kind"] == "ROLLBACK" else r["verdict"]["reason"]
            self.assertEqual((x["where"], x["seq"], x["kind"], x["ts"], x["decided_by"], x["reason"], x["parent"]),
                             (where, r["seq"], r["kind"], r["ts"], r["decided_by"], reason, r["parent"]))
            cand = next(c for c in self.recs if c["kind"] == "CANDIDATE" and c["candidate_id"] == cid)
            self.assertEqual([(q["req_id"], q["i"]) for q in x["cites"]],
                             [(q["req_id"], q["i"]) for q in cand["card"]["cited"]])
        self.assertEqual([x["seq"] for x in self.data["rollbacks"]], sorted(x["seq"] for x in self.data["rollbacks"]))

    def test_a_rollback_is_decided_by_its_own_line_not_the_keep(self):
        rb = next(r for r in self.recs if r["kind"] == "ROLLBACK")
        keep = next(r for r in self.recs if r["kind"] == "VERDICT" and r.get("decision") == "KEPT"
                    and r["candidate_id"] == rb["candidate_id"])
        self.assertNotEqual(rb["decided_by"], keep["decided_by"], "the sample must tell the two apart")
        ch = next(c for c in self.data["changes"] if c["id"] == rb["candidate_id"])
        self.assertEqual((ch["decided_by"], ch["kept_by"]), (rb["decided_by"], keep["decided_by"]))
        self.assertEqual(ch["rollback"]["decided_by"], rb["decided_by"])
        text = changelog(self.path)
        sec = text[text.index(f"`{rb['candidate_id']}`"):]
        sec = sec[:sec.index("\n## ")]
        self.assertIn(f"decided by {rb['decided_by']}", sec)
        self.assertIn(f"kept by {keep['decided_by']}", sec)

    def test_lock_in_the_feed_equals_its_ledger_line(self):
        lk = [r for r in self.recs if r["kind"] == "LOCK"][-1]
        self.assertEqual(self.data["lock"], dict(lk["lock"], seq=lk["seq"], ts=lk["ts"], candidate_id=lk["candidate_id"],
                                                 decided_by=lk["decided_by"]))
        self.assertEqual(self.data["feed"]["lock"], {"lift_pp": lk["lock"]["lift_pp"], "ci": lk["lock"]["ci"],
                                                     "n": lk["lock"]["n"]})

    def test_no_lock_line_means_no_lock(self):
        p = self.tmp / "nolock.jsonl"
        for r in self.recs:
            if r["kind"] == "LOCK":
                break
            append(r["kind"], {k: v for k, v in r.items() if k not in ("seq", "ts", "prev_hash", "hash", "kind")},
                   p, now=r["ts"], outputs=False)
        d = dashboard_data(p)
        self.assertIsNone(d["lock"])
        self.assertIsNone(d["feed"]["lock"])

    def test_staircase_steps_carry_their_n_and_source_line(self):
        st, sn = self.data["feed"]["staircase"], self.data["staircase_n"]
        self.assertEqual(len(sn), len(st))
        aa = next(r for r in self.recs if r["kind"] == "AA")
        self.assertEqual(sn[0], {"seq": aa["seq"], "pairs": aa["aa"]["pairs"]})
        by_seq = {r["seq"]: r for r in self.recs}
        for step, n in zip(st[1:], sn[1:]):
            src = by_seq[n["seq"]]
            if step["label"].startswith("rollback"):
                self.assertEqual(src["kind"], "ROLLBACK")
                parent = next(i for i, s in enumerate(st) if s["champion_id"] == step["champion_id"])
                self.assertEqual(n["pairs"], sn[parent]["pairs"])
            else:
                self.assertEqual((src["decision"], src["candidate_id"], n["pairs"]),
                                 ("KEPT", step["champion_id"], src["verdict"]["pairs"]))


class MadridTime(unittest.TestCase):
    def test_utc_to_madrid_with_eu_summer_time(self):
        for ts, want in (("2026-11-28T10:44:00.000Z", "11:44"), ("2026-07-01T10:00:00Z", "12:00"),
                         ("2026-03-29T00:59:59Z", "01:59"), ("2026-03-29T01:00:00Z", "03:00"),
                         ("2026-10-25T00:59:00Z", "02:59"), ("2026-10-25T01:00:00Z", "02:00"),
                         ("2026-12-31T23:30:00Z", "00:30")):
            self.assertEqual(render.madrid(ts).strftime("%H:%M"), want, ts)
        self.assertEqual(render.madrid("2026-12-31T23:30:00Z").strftime("%Y-%m-%d"), "2027-01-01")
        self.assertEqual(render.madrid_label("2026-11-28T10:44:00.000Z"), "2026-11-28 11:44 Madrid")

    def test_changelog_prints_madrid_times(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="l8-tz-"))
        try:
            recs = sample.build(tmp / "ledger.jsonl")
            text = changelog(tmp / "ledger.jsonl")
            for r in recs:
                if r["kind"] in ("CANDIDATE", "LOCK", "ROLLBACK"):
                    self.assertIn(render.madrid_label(r["ts"]), text)
                self.assertNotIn(r["ts"], text, "no raw UTC stamps on display")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class PinnedRegressions(Base):
    def test_pinned_count_is_distinct_cases_over_kept_verdicts(self):
        kept = [r for r in self.recs if r["kind"] == "VERDICT" and r.get("decision") == "KEPT"]
        self.assertTrue(all(r.get("pinned") for r in kept), "every sample keep pins its fixed losses")
        ids = {p for r in kept for p in r["pinned"]}
        self.assertEqual(self.data["regressions"], {
            "pinned": len(ids), "keeps": len(kept),
            "by": [{"candidate_id": r["candidate_id"], "seq": r["seq"], "n": len(r["pinned"])} for r in kept]})

    def test_pinned_rides_only_on_a_kept_verdict(self):
        keep = sample.body("VERDICT")
        self.assertIn("pinned", keep)
        for bad in ([], [""], "r-1", [1]):
            with self.assertRaises(LedgerError, msg=repr(bad)):
                append("VERDICT", dict(keep, pinned=bad), self.path, outputs=False)
        live = sample.body("VERDICT_LIVE")
        with self.assertRaises(LedgerError):
            append("VERDICT", dict(live, pinned=["r-1"]), self.path, outputs=False)
        n = len(read(self.path))
        self.assertEqual(append("VERDICT", keep, self.path, outputs=False)["seq"], n)

    def test_a_ledger_without_pins_counts_zero(self):
        p = self.tmp / "nopin.jsonl"
        for r in self.recs:
            body = {k: v for k, v in r.items() if k not in ("seq", "ts", "prev_hash", "hash", "kind", "pinned")}
            append(r["kind"], copy.deepcopy(body), p, now=r["ts"], outputs=False)
        d = dashboard_data(p)
        self.assertEqual((d["regressions"]["pinned"], [x["n"] for x in d["regressions"]["by"]]),
                         (0, [0, 0, 0]))


if __name__ == "__main__":
    unittest.main()
