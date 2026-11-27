"""L8: hash chain, per-kind fields, feed numbers equal ledger values, CHANGELOG from the ledger alone."""
import copy
import json
import pathlib
import shutil
import tempfile
import unittest

from coach import contracts as C
from coach.ledger import (GENESIS, KIND_FIELDS, BASE_REQUIRED, LedgerError, append, changelog, feed,
                          read, repair, verify, verify_report)
from coach.ledger import sample

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _write_lines(path, recs):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in recs:
            f.write(C.canonical_json(r) + "\n")


def _tamper(test, src, dst, i, old, new):
    """Write src with one replacement on line i to dst (LF endings, so only the edit can fail it)."""
    lines = src.read_text(encoding="utf-8").splitlines()
    edited = lines[i].replace(old, new, 1)
    test.assertNotEqual(edited, lines[i], f"tamper {old!r} -> {new!r} did not change line {i}")
    lines[i] = edited
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return dst


def _rehash(recs):
    """Re-link a list of records into a valid chain (what a careful forger would do)."""
    prev = GENESIS
    for i, r in enumerate(recs):
        r["seq"], r["prev_hash"] = i, prev
        r.pop("hash", None)
        r["hash"] = C.canonical_hash(r)
        prev = r["hash"]
    return recs


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="l8-"))
        self.path = self.tmp / "ledger.jsonl"
        self.recs = sample.build(self.path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def of_kind(self, kind):
        return [r for r in self.recs if r["kind"] == kind]


class Chain(Base):
    def test_append_adds_seq_ts_prev_hash_hash(self):
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), len(self.recs))
        prev = GENESIS
        for i, (line, r) in enumerate(zip(lines, self.recs)):
            self.assertEqual(r["seq"], i)
            self.assertEqual(r["prev_hash"], prev)
            body = {k: v for k, v in r.items() if k != "hash"}
            self.assertEqual(r["hash"], C.canonical_hash(body))
            self.assertEqual(line, C.canonical_json(r), "each line is the canonical JSON of its record")
            self.assertTrue(C._is_iso_utc(r["ts"]))
            prev = r["hash"]

    def test_sample_chain_verifies(self):
        self.assertEqual(verify_report(self.path), [])
        self.assertTrue(verify(self.path))
        self.assertEqual(read(self.path), self.recs)

    def test_every_tampered_byte_fails(self):
        raw = self.path.read_bytes()
        lines = raw.split(b"\n")
        target = next(i for i, r in enumerate(self.recs) if r["kind"] == "VERDICT" and r.get("decision"))
        start = sum(len(l) + 1 for l in lines[:target])
        bad = self.tmp / "bad.jsonl"
        for pos in range(start, start + len(lines[target])):
            b = bytearray(raw)
            b[pos] = ord("x") if b[pos] != ord("x") else ord("y")
            bad.write_bytes(bytes(b))
            self.assertFalse(verify(bad), f"byte {pos - start} of line {target} tampered, chain still verified")

    def test_rehashed_edit_breaks_the_next_link(self):
        recs = copy.deepcopy(self.recs)
        v = next(r for r in recs if r.get("decision") == "ROLLED_BACK")
        v["decision"] = "KEPT"
        v.pop("hash")
        v["hash"] = C.canonical_hash(v)
        _write_lines(self.tmp / "bad.jsonl", recs)
        self.assertFalse(verify(self.tmp / "bad.jsonl"))

    def test_deleted_swapped_inserted_lines_fail(self):
        for mutate in (lambda rs: rs.pop(3), lambda rs: rs.insert(2, rs.pop(4)),
                       lambda rs: rs.insert(5, copy.deepcopy(rs[5]))):
            recs = copy.deepcopy(self.recs)
            mutate(recs)
            _write_lines(self.tmp / "bad.jsonl", recs)
            self.assertFalse(verify(self.tmp / "bad.jsonl"))

    def test_torn_tail_fails_then_repairs(self):
        with open(self.path, "ab") as f:
            f.write(b'{"seq": 99, "kind": "ENV')
        self.assertFalse(verify(self.path))
        with self.assertRaises(LedgerError):
            append("ENV_EVENT", sample.body("ENV_EVENT"), self.path, outputs=False)
        self.assertGreater(repair(self.path), 0)
        self.assertTrue(verify(self.path))
        rec = append("ENV_EVENT", sample.body("ENV_EVENT"), self.path, outputs=False)
        self.assertEqual(rec["seq"], len(self.recs))

    def test_append_refuses_a_broken_chain(self):
        _tamper(self, self.path, self.path, 2, '"tier":"A"', '"tier":"B"')
        with self.assertRaises(LedgerError):
            append("HUMAN_STEP", sample.body("HUMAN_STEP"), self.path, outputs=False)

    def test_append_refuses_reserved_keys_and_writes_nothing_on_error(self):
        before = self.path.read_bytes()
        for key in ("seq", "ts", "prev_hash", "hash"):
            body = dict(sample.body("HUMAN_STEP"), **{key: "x"})
            with self.assertRaises(LedgerError):
                append("HUMAN_STEP", body, self.path, outputs=False)
        with self.assertRaises(LedgerError):
            append("HUMAN_STEP", {"engine": "twin"}, self.path, outputs=False)
        self.assertEqual(self.path.read_bytes(), before)

    def test_empty_ledger_starts_at_genesis(self):
        p = self.tmp / "new" / "ledger.jsonl"
        self.assertTrue(verify(p) is False or not p.exists())
        rec = append("PREREG", sample.body("PREREG"), p, outputs=False)
        self.assertEqual((rec["seq"], rec["prev_hash"]), (0, GENESIS))
        self.assertTrue(verify(p))


class Kinds(Base):
    def test_every_kind_has_a_field_spec_and_appears_in_the_sample(self):
        self.assertEqual(set(KIND_FIELDS), set(C.LEDGER_KINDS))
        self.assertEqual({r["kind"] for r in self.recs}, set(C.LEDGER_KINDS))

    def test_every_line_carries_its_kinds_fields(self):
        for r in self.recs:
            self.assertEqual(C.errors("LedgerRecord", r, strict=False), [], r["seq"])
            for f in BASE_REQUIRED + tuple(n for n in KIND_FIELDS[r["kind"]] if not n.endswith("?")):
                self.assertIn(f, r, f"{r['kind']} seq {r['seq']} lacks {f}")

    def test_missing_required_field_is_refused_by_append_and_verify(self):
        for kind in C.LEDGER_KINDS:
            rec = self.of_kind(kind)[0]
            body = {k: v for k, v in rec.items() if k not in ("seq", "ts", "prev_hash", "hash", "kind")}
            required = BASE_REQUIRED + tuple(n for n in KIND_FIELDS[kind] if not n.endswith("?"))
            self.assertTrue(required)
            for f in required:
                cut = {k: v for k, v in body.items() if k != f}
                with self.assertRaises(LedgerError, msg=f"{kind} without {f}"):
                    append(kind, cut, self.tmp / "x.jsonl", outputs=False)
                recs = copy.deepcopy(self.recs)
                del recs[rec["seq"]][f]
                _write_lines(self.tmp / "bad.jsonl", _rehash(recs))
                self.assertFalse(verify(self.tmp / "bad.jsonl"), f"{kind} without {f} verified")
        self.assertFalse((self.tmp / "x.jsonl").exists())

    def test_a_round_with_no_finalist_needs_no_card(self):
        # L7 logs a round without a finalist as one CANDIDATE NO_FINALIST line: it has no card and no diff
        body = {k: v for k, v in self.of_kind("CANDIDATE")[0].items()
                if k not in ("seq", "ts", "prev_hash", "hash", "kind", "card", "diff", "screen", "decision")}
        p = self.tmp / "nf.jsonl"
        self.assertEqual(append("CANDIDATE", dict(body, decision="NO_FINALIST"), p, outputs=False)["seq"], 0)
        with self.assertRaises(LedgerError):  # any other candidate line still needs its card and diff
            append("CANDIDATE", body, p, outputs=False)
        self.assertTrue(verify(p))

    def test_unknown_and_foreign_fields_are_refused(self):
        with self.assertRaises(LedgerError):
            append("HUMAN_STEP", dict(sample.body("HUMAN_STEP"), mood="great"), self.path, outputs=False)
        with self.assertRaises(LedgerError):  # a LOCK body on a HUMAN_STEP
            append("HUMAN_STEP", dict(sample.body("HUMAN_STEP"), lock=sample.body("LOCK")["lock"]),
                   self.path, outputs=False)

    def test_verdict_decision_must_match_the_gate(self):
        keep = sample.body("VERDICT")
        self.assertEqual(keep["verdict"]["decision"], "KEEP")
        for bad in (dict(keep, decision="ROLLED_BACK"), {k: v for k, v in keep.items() if k != "rates"},
                    {k: v for k, v in keep.items() if k != "day_false_keep_bound"}):
            with self.assertRaises(LedgerError):
                append("VERDICT", bad, self.path, outputs=False)
        live = sample.body("VERDICT_LIVE")
        self.assertEqual(live["verdict"]["decision"], "CONTINUE")
        with self.assertRaises(LedgerError):
            append("VERDICT", dict(live, decision="KEPT"), self.path, outputs=False)
        append("VERDICT", live, self.path, outputs=False)

    def test_rejected_lint_needs_a_blocking_item_and_reasons_are_closed(self):
        rej = sample.body("CANDIDATE_REJECTED")
        with self.assertRaises(LedgerError):
            append("CANDIDATE", dict(rej, lint=[]), self.path, outputs=False)
        with self.assertRaises(LedgerError):
            append("ROLLBACK", dict(sample.body("ROLLBACK"), reason="it felt worse"), self.path, outputs=False)
        with self.assertRaises(LedgerError):
            append("HUMAN_STEP", dict(sample.body("HUMAN_STEP"), decided_by="simeon"), self.path, outputs=False)


class Feed(Base):
    def setUp(self):
        super().setUp()
        self.feed = feed(self.path)

    def test_feed_is_a_valid_frozen_feed(self):
        C.validate("Feed", self.feed)

    def test_meta_and_band(self):
        pre, aa = self.of_kind("PREREG")[-1], self.of_kind("AA")[-1]
        m = self.feed["meta"]
        changes = self.of_kind("METRIC_CHANGE")
        self.assertEqual(m["metric"], changes[-1]["metric"] if changes else pre["prereg"]["metric"])
        self.assertEqual(m["prereg_hash"], C.canonical_hash(pre["prereg"]))
        self.assertEqual((m["tier"], m["engine"], m["updated"]),
                         (self.recs[-1]["tier"], self.recs[-1]["engine"], self.recs[-1]["ts"]))
        self.assertEqual(self.feed["aa_band"], aa["band"])

    def test_staircase_steps_equal_ledger_rates(self):
        aa = self.of_kind("AA")[-1]
        st = self.feed["staircase"]
        self.assertEqual((st[0]["step"], st[0]["champion_id"], st[0]["select_rate"], st[0]["ts"]),
                         (0, aa["candidate_id"], aa["rates"]["select"], aa["ts"]))
        kept = [r for r in self.recs if r.get("decision") == "KEPT"]
        rolled = self.of_kind("ROLLBACK")
        self.assertEqual(len(st), 1 + len(kept) + len(rolled))
        by_id = {s["champion_id"]: s for s in st[1:] if not s["label"].startswith("rollback")}
        for r in kept:
            self.assertEqual(by_id[r["candidate_id"]]["select_rate"], r["rates"]["select"])
            self.assertEqual(by_id[r["candidate_id"]]["ts"], r["ts"])
        lock = self.of_kind("LOCK")[-1]
        self.assertEqual(by_id[lock["candidate_id"]]["lock_rate"], lock["lock"]["rate"])
        self.assertEqual(st[0]["lock_rate"], lock["lock"]["v0_rate"])
        self.assertEqual([s["step"] for s in st], list(range(len(st))))

    def test_rollback_step_returns_to_the_parent_rate(self):
        rb = self.of_kind("ROLLBACK")[-1]
        step = next(s for s in self.feed["staircase"] if s["label"].startswith("rollback"))
        parent = next(s for s in self.feed["staircase"] if s["champion_id"] == rb["parent"])
        self.assertEqual((step["champion_id"], step["select_rate"], step["ts"]),
                         (rb["parent"], parent["select_rate"], rb["ts"]))

    def test_candidates_equal_their_ledger_line(self):
        ids = []
        for c in self.feed["candidates"]:
            rec = self.recs[c["ledger_seq"]]
            self.assertEqual(rec["candidate_id"], c["id"])
            later = [r for r in self.recs if r.get("candidate_id") == c["id"]
                     and r["kind"] in ("CANDIDATE", "VERDICT", "ROLLBACK")]
            self.assertEqual(rec, later[-1], "ledger_seq points at the candidate's latest line")
            v = next((r["verdict"] for r in reversed(later) if "verdict" in r), None)
            if v:
                self.assertEqual((c["k"], c["m"], c["L"]), (v["k"], v["m"], v["L"]))
            else:
                self.assertEqual((c["k"], c["m"], c["L"]), (0, 0, 0))
            decided = [("ROLLED_BACK" if r["kind"] == "ROLLBACK" else r.get("decision")) for r in later]
            dec = next((d for d in reversed(decided) if d not in (None, "PLANTED")), None)
            self.assertEqual(c["decision"], dec)
            ids.append(c["id"])
        self.assertEqual(ids, list(dict.fromkeys(r["candidate_id"] for r in self.of_kind("CANDIDATE"))))
        rb = next(c for c in self.feed["candidates"] if c["decision"] == "ROLLED_BACK")
        self.assertTrue(C.is_reason(rb["reason"]))
        rej = next(c for c in self.feed["candidates"] if c["decision"] == "REJECTED_LINT")
        self.assertTrue(rej["reason"].startswith("lint:"))

    def test_funnel_counts_ledger_lines(self):
        cands = self.of_kind("CANDIDATE")
        cid = lambda rs: {r["candidate_id"] for r in rs}
        proposed = cid(cands)
        rejected = cid(r for r in cands if r.get("decision") in ("REJECTED_LINT", "PROPOSED_ONLY"))
        screened = cid(r for r in cands if "screen" in r)
        gated = cid(r for r in self.of_kind("VERDICT"))
        kept = cid(r for r in self.of_kind("VERDICT") if r.get("decision") == "KEPT")
        self.assertEqual(self.feed["funnel"], {"proposed": len(proposed), "lint_pass": len(proposed - rejected),
                                               "screened": len(screened), "gated": len(gated), "kept": len(kept)})

    def test_production_live_lock(self):
        prod = [r for r in self.recs if "production" in r][-1]["production"]
        self.assertEqual(self.feed["production"], prod)
        lv = [r for r in self.of_kind("VERDICT") if r["verdict"]["decision"] == "CONTINUE"][-1]
        self.assertEqual(self.feed["live"], {"candidate_id": lv["candidate_id"], "k": lv["verdict"]["k"],
                                             "m": lv["verdict"]["m"], "L": lv["verdict"]["L"],
                                             "pairs": lv["verdict"]["pairs"],
                                             "n_max": self.of_kind("PREREG")[-1]["prereg"]["n_max"]})
        lk = self.of_kind("LOCK")[-1]["lock"]
        self.assertEqual(self.feed["lock"], {"lift_pp": lk["lift_pp"], "ci": lk["ci"], "n": lk["n"]})

    def test_every_number_in_the_feed_is_a_ledger_value(self):
        def nums(x, out):
            if isinstance(x, bool):
                return out
            if isinstance(x, (int, float)):
                out.append(x)
            elif isinstance(x, dict):
                for v in x.values():
                    nums(v, out)
            elif isinstance(x, list):
                for v in x:
                    nums(v, out)
            return out
        ledger_nums = set(nums(self.recs, []))
        # funnel counts, step and ledger_seq are line counts and positions, tested above
        f = self.feed
        values = nums([{k: v for k, v in s.items() if k != "step"} for s in f["staircase"]], []) + nums(
            [{k: v for k, v in c.items() if k != "ledger_seq"} for c in f["candidates"] if c["decision"]
             not in (None, "REJECTED_LINT", "PROPOSED_ONLY", "NO_FINALIST")], []) + nums(
            [f[k] for k in ("aa_band", "archetype_grid", "production", "live", "lock")], [])
        self.assertGreater(len(values), 30)
        for x in values:
            self.assertIn(x, ledger_nums, f"feed number {x} is not a ledger value")

    def test_archetype_grid_equals_ledger_rates(self):
        aa = self.of_kind("AA")[-1]["rates"]["per_arch"]
        champ = self.feed["staircase"][-1]["champion_id"]
        kept = [r for r in self.of_kind("VERDICT") if r.get("decision") == "KEPT" and r["candidate_id"] == champ]
        champ_rates = kept[-1]["rates"]["per_arch"] if kept else aa
        grid = {g["archetype"]: g for g in self.feed["archetype_grid"]}
        self.assertEqual(set(grid), set(aa) & set(champ_rates))
        for a, g in grid.items():
            self.assertEqual((g["v0"], g["champion"]), (aa[a], champ_rates[a]))

    def test_feed_refuses_a_broken_chain(self):
        t = next(r["seq"] for r in self.recs if r["kind"] == "VERDICT" and r.get("decision") == "KEPT")
        k = self.recs[t]["verdict"]["k"]
        bad = _tamper(self, self.path, self.tmp / "bad.jsonl", t, f'"k":{k},', f'"k":{k - 1},')
        with self.assertRaises(LedgerError):
            feed(bad)

    def test_a_rerun_aa_moves_the_v0_baseline(self):
        aa = sample.body("AA")
        aa["rates"] = {"select": 0.25, "per_arch": {a: 0.11 for a in aa["rates"]["per_arch"]}}
        rec = append("AA", aa, self.path, outputs=False)
        f = feed(self.path)
        self.assertEqual((f["staircase"][0]["select_rate"], f["staircase"][0]["ts"]), (0.25, rec["ts"]))
        self.assertEqual({g["v0"] for g in f["archetype_grid"]}, {0.11})


class Changelog(Base):
    def test_renders_from_the_ledger_alone(self):
        import builtins
        import io
        from unittest import mock
        opened, real = [], io.open

        def spy(file, *a, **kw):
            opened.append(pathlib.Path(file).resolve() if isinstance(file, (str, pathlib.PurePath)) else file)
            return real(file, *a, **kw)
        alone = pathlib.Path(tempfile.mkdtemp(prefix="l8-alone-"))
        try:
            shutil.copy(self.path, alone / "ledger.jsonl")
            for junk in ("feed.json", "feed.js", "CHANGELOG.md"):  # decoys a renderer must not read
                (alone / junk).write_text("KEPT 99.9% decoy", encoding="utf-8")
            with mock.patch.object(io, "open", spy), mock.patch.object(builtins, "open", spy):
                text = changelog(alone / "ledger.jsonl")
            self.assertEqual(set(opened), {(alone / "ledger.jsonl").resolve()}, "changelog read only the ledger")
            self.assertEqual(text, changelog(self.path))
            self.assertNotIn("decoy", text)
        finally:
            shutil.rmtree(alone, ignore_errors=True)

    def test_every_candidate_shows_edit_evidence_and_decision(self):
        text = changelog(self.path)
        self.assertNotIn("WARNING", text)
        for c in self.of_kind("CANDIDATE"):
            self.assertIn(f"`{c['candidate_id']}`", text)
            for q in c["card"]["cited"]:
                self.assertIn(q["quote"], text)
                self.assertIn(f"{q['req_id']}:{q['i']}", text)
            after = c["diff"]["after"]
            self.assertIn(after if isinstance(after, str) else C.text_leaves(after)[0], text)
        for v in self.of_kind("VERDICT"):
            if v.get("decision"):
                vv = v["verdict"]
                self.assertIn(f"k={vv['k']} of m={vv['m']}", text)
                self.assertIn(f"L={vv['L']:g}", text)
                if vv["reason"]:
                    self.assertIn(vv["reason"], text)
        for d in ("KEPT", "ROLLED_BACK", "INCONCLUSIVE", "REJECTED_LINT", "PROPOSED_ONLY", "NO_FINALIST"):
            self.assertIn(d, text)
        order = [text.index(f"`{c['candidate_id']}`") for c in self.of_kind("CANDIDATE")
                 if c is next(x for x in self.of_kind("CANDIDATE") if x["candidate_id"] == c["candidate_id"])]
        self.assertEqual(order, sorted(order), "entries follow ledger order")

    def test_a_quote_cannot_break_out_of_its_block(self):
        body = sample.body("CANDIDATE_REJECTED")
        body = copy.deepcopy(body)
        body["candidate_id"] = "cx"
        body["card"]["cited"][0]["quote"] = "fine.\n## KEPT `cx`\n> forged"
        append("CANDIDATE", body, self.path, outputs=False)
        text = changelog(self.path)
        self.assertNotIn("\n## KEPT `cx`", text)

    def test_tampered_ledger_renders_a_warning(self):
        bad = _tamper(self, self.path, self.tmp / "bad.jsonl", 1, '"tier":"A"', '"tier":"C"')
        self.assertTrue(changelog(bad).startswith("> WARNING: ledger chain does not verify"))

    def test_a_structurally_broken_line_still_renders_the_prefix_with_a_warning(self):
        t = next(r["seq"] for r in self.recs if r.get("decision") == "KEPT")
        recs = copy.deepcopy(self.recs)
        del recs[t]["rates"]  # a KEPT verdict without its rates: the fold would need them
        _write_lines(self.tmp / "bad.jsonl", recs)
        text = changelog(self.tmp / "bad.jsonl")
        self.assertTrue(text.startswith("> WARNING: ledger chain does not verify"))
        self.assertIn(f"Only the {t} lines before the first broken one", text)
        self.assertIn("**Decision: PENDING**", text)  # c01's verdict line is the broken one
        self.assertNotIn("**LOCK**", text, "nothing after the break is rendered")


class Outputs(Base):
    def test_append_rewrites_feed_json_js_and_changelog(self):
        append("HUMAN_STEP", sample.body("HUMAN_STEP"), self.path)
        fj = json.loads((self.tmp / "feed.json").read_text(encoding="utf-8"))
        self.assertEqual(fj, feed(self.path))
        js = (self.tmp / "feed.js").read_text(encoding="utf-8")
        self.assertTrue(js.startswith("window.COACH_DATA = "))
        data = json.loads(js[len("window.COACH_DATA = "):].rstrip().rstrip(";"))
        self.assertEqual(data["feed"], fj)
        self.assertTrue(data["chain"]["ok"])
        self.assertEqual(data["chain"]["head"], read(self.path)[-1]["hash"])
        self.assertEqual((self.tmp / "CHANGELOG.md").read_text(encoding="utf-8"), changelog(self.path))
        self.assertEqual([e["id"] for e in data["changes"]], [c["id"] for c in fj["candidates"]])

    def test_an_output_failure_does_not_read_as_a_refused_append(self):
        from unittest import mock
        from coach.ledger import render
        with mock.patch.object(render, "write_outputs", side_effect=PermissionError("feed.js held open")):
            rec = append("HUMAN_STEP", sample.body("HUMAN_STEP"), self.path)
        self.assertEqual(read(self.path)[-1], rec, "the line is written and append returned it")


class Dashboard(unittest.TestCase):
    page = (ROOT / "dashboard" / "index.html")

    def test_opens_from_file_with_no_network(self):
        html = self.page.read_text(encoding="utf-8")
        import re
        urls = re.findall(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\"'`)<>]*", html)
        self.assertEqual(set(urls) - {"http://www.w3.org/2000/svg"}, set(), "no remote URLs")
        self.assertEqual(re.findall(r"""(?:src|href)\s*=\s*["']//""", html), [], "no protocol-relative URLs")
        for banned in ("fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "import(", "@import", "<link"):
            self.assertNotIn(banned, html)
        srcs = re.findall(r"""src\s*=\s*["']([^"']+)["']""", html)
        self.assertIn("sample-feed.js", " ".join(srcs) + html)
        self.assertIn("../runs/feed.js", html)
        self.assertTrue((ROOT / "dashboard" / "sample-feed.js").is_file())

    def test_has_every_panel_and_both_themes(self):
        html = self.page.read_text(encoding="utf-8")
        for el in ("staircase", "lock", "band", "funnel", "grid", "live", "changes", "production", "chain"):
            self.assertIn(f'id="{el}"', html, el)
        self.assertIn("prefers-color-scheme: dark", html)
        self.assertIn('data-theme="dark"', html)

    def test_sample_feed_is_generated_from_the_sample_ledger(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="l8-sample-"))
        try:
            sample.build(tmp / "ledger.jsonl", outputs=True)
            want = (tmp / "feed.js").read_text(encoding="utf-8").replace(
                "window.COACH_DATA = ", "window.COACH_SAMPLE = ", 1)
            self.assertEqual((ROOT / "dashboard" / "sample-feed.js").read_text(encoding="utf-8"), want,
                             "regenerate with: python -I coach/ledger/sample.py")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
