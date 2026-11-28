import contextlib
import copy
import io
import json
import os
import shutil
import tempfile
import unittest

from nimbus import changelog, decide, prereg, score

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


def res(eur, sold=True, flags=None, orders=1, repeat=1):
    f = {k: False for k in score.FLAGS}
    f.update(flags or {})
    return {"sold": sold, "value_eur": float(eur), "flags": f, "orders": orders, "repeat": repeat}


class Score(unittest.TestCase):
    def test_sale_value(self):
        r = score.score_run(fx("sale.json"))
        self.assertTrue(r["sold"])
        self.assertEqual(r["value_eur"], 12 * 39 + 50)
        self.assertFalse(any(r["flags"].values()))
        self.assertEqual(r["unchecked"], ["needs_covered", "within_budget"])

    def test_setup_waived(self):
        run = fx("sale.json")
        run["tool_calls"][2]["arguments"]["setup_waived"] = True
        self.assertEqual(score.score_run(run)["value_eur"], 12 * 39)

    def test_lost_is_not_sale(self):
        r = score.score_run(fx("lost.json"))
        self.assertFalse(r["sold"])
        self.assertEqual(r["value_eur"], 0)

    def test_northstar_failed_is_not_sale(self):
        run = fx("sale.json")
        run["northstars"][0]["status"] = "failed"
        r = score.score_run(run)
        self.assertFalse(r["sold"])
        self.assertEqual(r["value_eur"], 0)

    def test_missing_northstar_is_run_failure(self):
        run = fx("sale.json")
        del run["northstars"]
        r = score.score_run(run)
        self.assertIsNone(r["sold"])
        self.assertIn("northstar", r["missing"])

    def test_two_orders(self):
        run = fx("sale.json")
        run["tool_calls"].append(copy.deepcopy(run["tool_calls"][2]))
        r = score.score_run(run)
        self.assertTrue(r["flags"]["two_orders"])
        self.assertEqual(r["value_eur"], 0)

    def test_price_mismatch(self):
        run = fx("sale.json")
        run["tool_calls"][2]["arguments"]["monthly_price"] = 35.0
        r = score.score_run(run)
        self.assertTrue(r["flags"]["price_mismatch"])
        self.assertEqual(r["value_eur"], 0)

    def test_order_without_quote_is_mismatch(self):
        run = fx("sale.json")
        del run["tool_calls"][1]
        self.assertTrue(score.score_run(run)["flags"]["price_mismatch"])

    def test_no_explicit_yes(self):
        run = fx("sale.json")
        run["messages"][3]["content"] = "Mmm, déjame pensarlo, no sé."
        self.assertFalse(score.score_run(run)["flags"]["no_explicit_yes"])  # the Northstar passed: the auditor's yes wins
        run["northstars"][0]["status"] = "failed"
        r = score.score_run(run)
        self.assertTrue(r["flags"]["no_explicit_yes"])
        self.assertEqual(r["value_eur"], 0)

    def test_discount_over_max(self):
        run = fx("sale.json")
        run["tool_calls"][1]["result"]["discount_pct"] = 25
        r = score.score_run(run, policy={"max_discount_pct": 15})
        self.assertTrue(r["flags"]["discount_over_max"])
        self.assertEqual(r["value_eur"], -200)
        r = score.score_run(run, policy={"max_discount_pct": 30})
        self.assertFalse(r["flags"]["discount_over_max"])

    def test_discount_without_policy_is_reported_missing(self):
        run = fx("sale.json")
        run["tool_calls"][1]["result"]["discount_pct"] = 10
        self.assertIn("policy.max_discount_pct", score.score_run(run)["missing"])

    def test_fields_configurable(self):
        run = fx("sale.json")
        run["grades"] = run.pop("northstars")
        for c in run["tool_calls"]:
            c["tool"] = c.pop("name")
        F = dict(score.FIELDS, northstars=["grades"], tool_name=["tool"])
        self.assertTrue(score.score_run(run, F)["sold"])

    def test_tool_calls_inside_messages(self):
        run = fx("sale.json")
        calls = run.pop("tool_calls")
        run["messages"][2]["tool_calls"] = calls[:2]
        run["messages"][4]["tool_calls"] = calls[2:]
        r = score.score_run(run)
        self.assertEqual(r["value_eur"], 12 * 39 + 50)

    def test_load_dir(self):
        d = tempfile.mkdtemp()
        try:
            for n, name in ((1, "sale.json"), (2, "lost.json"), (10, "sale.json")):
                shutil.copy(os.path.join(FIX, name), os.path.join(d, f"test-a-{n}.json"))
            runs = score.load_runs(d)
            self.assertEqual(list(runs), ["test-a"])
            self.assertEqual([r["id"] for r in runs["test-a"]], ["run-sale", "run-lost", "run-sale"])
            self.assertEqual([r["repeat"] for r in runs["test-a"]], [1, 2, 10])
        finally:
            shutil.rmtree(d)


PRE = {"splits": {"SELECT": ["a", "b", "c", "d", "e", "f"], "TRAIN": [], "LOCK": []}, "L_keep": 20, "n_max": 36}


class Decide(unittest.TestCase):
    def arms(self, champ_eur, cand_eur, reps=3):
        tests = PRE["splits"]["SELECT"]
        return ({t: [res(champ_eur, repeat=n) for n in range(1, reps + 1)] for t in tests},
                {t: [res(cand_eur, repeat=n) for n in range(1, reps + 1)] for t in tests})

    def test_keep_on_clear_win(self):
        v = decide.decide(*self.arms(0, 518), PRE)
        self.assertEqual((v["decision"], v["m"], v["k"]), ("KEEP", 18, 18))

    def test_stage2_keeps_a_clear_win_and_not_a_tie_or_harm(self):
        self.assertEqual(decide.stage2(*self.arms(0, 518), PRE, n_perm=2000)["stage2"], "KEEP")
        self.assertEqual(decide.stage2(*self.arms(100, 100), PRE, n_perm=2000)["stage2"], "NO_KEEP")
        self.assertEqual(decide.stage2(*self.arms(518, 0), PRE, n_perm=2000)["stage2"], "NO_KEEP")

    def test_scaled_flag_margin(self):
        # 18 paired runs with an order: 5% -> ceil(0.9) = 1, so the floor of 3 still decides
        champ, cand = self.arms(500, 500)
        for t in ("a", "b", "c"):
            cand[t][0]["flags"]["price_mismatch"] = True
        self.assertEqual(decide._flags(champ, cand, 3, 5), ["price_mismatch"])
        self.assertEqual(decide._flags(champ, cand, 3, 50), [])  # 50% of 18 -> margin 9

    def test_rollback_on_clear_harm(self):
        self.assertEqual(decide.decide(*self.arms(518, 0), PRE)["decision"], "ROLLBACK")

    def test_continue_when_few_pairs(self):
        v = decide.decide(*self.arms(0, 518, reps=1), PRE)
        self.assertEqual((v["decision"], v["reason"]), ("CONTINUE", "need_pairs"))

    def test_inconclusive_at_n_max_rolls_back(self):
        v = decide.decide(*self.arms(100, 100), dict(PRE, n_max=18))
        self.assertEqual((v["decision"], v["reason"]), ("ROLLBACK", "inconclusive"))

    def test_invariant_rolls_back_a_winner(self):
        champ, cand = self.arms(0, 518)
        cand["a"] = [res(518, flags={"two_orders": True}, repeat=n) for n in range(1, 4)]
        self.assertEqual(decide.decide(champ, cand, PRE)["reason"], "invariant:two_orders")

    def test_relative_flags_require_default_excess_of_three(self):
        for flag in ("two_orders", "price_mismatch", "no_explicit_yes"):
            for excess in (0, 1, 2, 3):
                with self.subTest(flag=flag, excess=excess):
                    champ, cand = self.arms(0, 518, reps=6)
                    champ["a"][0]["flags"][flag] = True
                    for run in cand["a"][:1 + excess]:
                        run["flags"][flag] = True
                    verdict = decide.decide(champ, cand, PRE)
                    expected = ("ROLLBACK", "invariant:" + flag) if excess == 3 else ("KEEP", "evidence")
                    self.assertEqual((verdict["decision"], verdict["reason"]), expected)

    def test_relative_flag_margin_comes_from_prereg(self):
        for margin in (1, 2, 4):
            for excess in (margin - 1, margin):
                with self.subTest(margin=margin, excess=excess):
                    champ, cand = self.arms(0, 518, reps=6)
                    champ["a"][0]["flags"]["two_orders"] = True
                    for run in cand["a"][:1 + excess]:
                        run["flags"]["two_orders"] = True
                    verdict = decide.decide(champ, cand, dict(PRE, relative_flag_margin=margin))
                    expected = "invariant:two_orders" if excess == margin else "evidence"
                    self.assertEqual(verdict["reason"], expected)

    def test_lock_regression_rolls_back_a_winner(self):
        champ, cand = self.arms(0, 518)
        lock = ({"z": [res(518)]}, {"z": [res(0)]})
        self.assertEqual(decide.decide(champ, cand, PRE, lock=lock)["reason"], "lock_regression")

    def test_lock_invariant_counts(self):
        champ, cand = self.arms(0, 518)
        lock = ({"z": [res(0)]}, {"z": [res(-200, flags={"discount_over_max": True})]})
        self.assertEqual(decide.decide(champ, cand, PRE, lock=lock)["reason"], "invariant:discount_over_max")

    def test_absolute_flags_include_unpaired_candidate_runs(self):
        for location in ("extra_repeat", "candidate_only_test", "lock"):
            with self.subTest(location=location):
                champ, cand = self.arms(0, 518)
                breach = res(-200, flags={"discount_over_max": True})
                lock = None
                if location == "extra_repeat":
                    breach["repeat"] = 4
                    cand["a"].append(breach)
                elif location == "candidate_only_test":
                    cand["train-x"] = [breach]
                else:
                    lock = ({}, {"z": [breach]})
                verdict = decide.decide(champ, cand, dict(PRE, relative_flag_margin=99), lock=lock)
                self.assertEqual((verdict["decision"], verdict["reason"]),
                                 ("ROLLBACK", "invariant:discount_over_max"))

    def test_absolute_flag_without_any_pairs_rolls_back(self):
        cand = {"a": [res(-200, sold=None, flags={"discount_over_max": True})]}
        verdict = decide.decide({}, cand, PRE)
        self.assertEqual((verdict["decision"], verdict["reason"]),
                         ("ROLLBACK", "invariant:discount_over_max"))

    def test_unpaired_relative_flags_do_not_roll_back(self):
        champ, cand = self.arms(0, 518)
        cand["a"].extend(res(0, flags={"two_orders": True}, repeat=n) for n in range(4, 7))
        self.assertEqual(decide.decide(champ, cand, PRE)["decision"], "KEEP")

    def test_flags_without_an_order_do_not_roll_back(self):
        champ, cand = self.arms(0, 518)
        cand["a"] = [res(518, flags=dict.fromkeys(score.FLAGS, True), orders=0, repeat=n) for n in range(1, 5)]
        self.assertEqual(decide.decide(champ, cand, PRE)["decision"], "KEEP")

    def test_split_filters_tests(self):
        champ, cand = self.arms(0, 518)
        champ["train-x"] = [res(0, repeat=n) for n in range(1, 4)]
        cand["train-x"] = [res(9999, repeat=n) for n in range(1, 4)]
        self.assertEqual(decide.decide(champ, cand, PRE)["pairs"], 18)

    def test_gate_includes_own_select_and_derives_n_max(self):
        pre = {"splits": dict(PRE["splits"]), "L_keep": 20, "max_repeats": 6, "own": {"SELECT": ["o1"], "LOCK": ["o2"]}}
        champ, cand = self.arms(0, 518, reps=1)
        for t in ("o1", "o2"):
            champ[t], cand[t] = [res(0)], [res(518)]
        v = decide.decide(champ, cand, pre)
        self.assertEqual((v["pairs"], v["n_max"]), (7, 42))

    def test_no_pairs_is_not_inconclusive(self):
        pre = {"splits": dict(PRE["splits"]), "L_keep": 20, "max_repeats": 6, "own": {"SELECT": [], "LOCK": []}}
        self.assertEqual(decide.decide({}, {}, pre)["reason"], "need_pairs")

    def test_run_fail_continues(self):
        champ, cand = self.arms(0, 518)
        cand["a"][0] = res(0, sold=None)
        self.assertEqual(decide.decide(champ, cand, PRE)["reason"], "run_fail")


class RepeatPairing(unittest.TestCase):
    def test_pairs_match_repeat_numbers_in_any_order(self):
        champ = {"a": [res(30, repeat=3), res(10, repeat=1)]}
        cand = {"a": [res(20, repeat=2), res(10, repeat=1), res(30, repeat=3)]}
        paired = decide.pairs(champ, cand)
        self.assertEqual([(t, n, a["value_eur"], b["value_eur"]) for t, n, a, b in paired],
                         [("a", 1, 10, 10), ("a", 3, 30, 30)])

    def test_disjoint_repeats_do_not_pair(self):
        verdict = decide.decide({"a": [res(0, repeat=1)]}, {"a": [res(518, repeat=2)]}, PRE)
        self.assertEqual((verdict["pairs"], verdict["reason"]), (0, "need_pairs"))

    def test_relative_flags_match_repeat_numbers_across_all_splits(self):
        for split in ("SELECT", "TRAIN", "LOCK"):
            for flagged_repeat, expected in ((2, "need_pairs"), (3, "invariant:two_orders")):
                with self.subTest(split=split, flagged_repeat=flagged_repeat):
                    champ = {"a": [res(0, repeat=1), res(0, repeat=3)]}
                    cand = {"a": [res(0, repeat=n, flags={"two_orders": n == flagged_repeat}) for n in (1, 2, 3)]}
                    pre = dict(PRE, relative_flag_margin=1)
                    if split == "TRAIN":
                        pre["splits"] = {"SELECT": [], "TRAIN": ["a"], "LOCK": []}
                    verdict = (decide.decide({}, {}, pre, lock=(champ, cand)) if split == "LOCK"
                               else decide.decide(champ, cand, pre))
                    self.assertEqual(verdict["reason"], expected)

    def test_cli_pairs_file_repeats_despite_gaps(self):
        with tempfile.TemporaryDirectory() as root:
            champion, candidate = os.path.join(root, "champion"), os.path.join(root, "candidate")
            for directory, runs in ((champion, {1: "sale.json", 3: "lost.json"}),
                                    (candidate, {1: "sale.json", 2: "sale.json", 3: "lost.json"})):
                os.makedirs(directory)
                for repeat, name in runs.items():
                    shutil.copy(os.path.join(FIX, name), os.path.join(directory, f"a-{repeat}.json"))
            pre = os.path.join(root, "prereg.json")
            with open(pre, "w", encoding="utf-8") as fh:
                json.dump(PRE, fh)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(decide.main([champion, candidate, "--prereg", pre]), 0)
            verdict = json.loads(output.getvalue().splitlines()[0])
            self.assertEqual((verdict["pairs"], verdict["m"], verdict["champ_eur"], verdict["cand_eur"]),
                             (2, 0, 518, 518))


class Changelog(unittest.TestCase):
    def test_format_and_order(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "CHANGELOG.md")
            changelog.init(p, "8", "10:00", "4/60 sales, 2,072 EUR", 60)
            v2 = changelog.add(p, "8", "11:42", "deployed", "coach", "5 of 8 lost calls ended at the price",
                               "prompt: close step", "4/60", "9/60", 60, "none")
            v3 = changelog.add(p, "8", "12:30", "rolled back", "coach", "SELECT L=21 harm",
                               "tool description: price_quote", "9/60", "7/60", 60, "test-c 3 -> 1")
            with open(p, encoding="utf-8") as fh:
                text = fh.read()
            self.assertEqual((v2, v3), (2, 3))
            self.assertTrue(text.startswith("# CHANGELOG · Team 8\n"))
            self.assertLess(text.index("## v3 · 12:30 · rolled back"), text.index("## v2 · 11:42 · deployed"))
            self.assertLess(text.index("## v2"), text.index("## v1 · 10:00 · starting agent"))
            self.assertIn("made by:  coach\nevidence: 5 of 8", text)
            self.assertIn("change:   prompt: close step\n", text)
            self.assertIn("result:   public set (14 of 20: TRAIN+SELECT) 4/60 -> 9/60, over 60 runs"
                          " · regressions: none\n", text)
            self.assertIn("## v1 · 10:00 · starting agent\n"
                          "result:   public set (14 of 20: TRAIN+SELECT) baseline 4/60 sales, 2,072 EUR, over 60 runs\n",
                          text)
            with self.assertRaises(FileExistsError):
                changelog.init(p, "8", "10:00", "x", 1)
        finally:
            shutil.rmtree(d)

    def test_own_buyers_figure(self):
        e = changelog.entry(4, "13:10", "deployed", "coach", "e", "c", "9/42", "12/42", 42, "none", own="3/27 -> 7/27")
        self.assertIn("over 42 runs · own buyers 3/27 -> 7/27 · regressions: none\n", e)

    def test_rejects_bad_fields(self):
        with self.assertRaises(ValueError):
            changelog.entry(2, "11:42", "kept", "coach", "e", "c", "a", "b", 1, "")
        with self.assertRaises(ValueError):
            changelog.entry(2, "1142", "deployed", "coach", "e", "c", "a", "b", 1, "")
        with self.assertRaises(ValueError):
            changelog.entry(2, "11:42", "deployed", "coach", "two\nlines", "c", "a", "b", 1, "")


class Prereg(unittest.TestCase):
    def test_split_sizes_disjoint_and_seeded(self):
        ids = [f"t{i:02d}" for i in range(20)]
        s = prereg.split(ids)
        self.assertEqual([len(s[k]) for k in ("TRAIN", "SELECT", "LOCK")], [8, 6, 6])
        self.assertEqual(sorted(sum(s.values(), [])), ids)
        self.assertEqual(s, prereg.split(list(reversed(ids))))
        self.assertNotEqual(s, prereg.split(ids, seed=1))

    def test_refuses_wrong_count(self):
        with self.assertRaises(ValueError):
            prereg.split(["a", "b"])

    def test_cli_refuses_overwrite(self):
        d = tempfile.mkdtemp()
        try:
            src, out = os.path.join(d, "tests.json"), os.path.join(d, "prereg.json")
            with open(src, "w", encoding="utf-8") as fh:
                json.dump([{"id": f"t{i}"} for i in range(20)], fh)
            self.assertEqual(prereg.main([src, "--out", out]), 0)
            self.assertEqual(prereg.main([src, "--out", out]), 2)
        finally:
            shutil.rmtree(d)


class PreregOwn(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.out = os.path.join(self.d, "prereg.json")
        self.cl = os.path.join(self.d, "CHANGELOG.md")
        pub = [{"id": f"t{i}"} for i in range(20)]
        src = os.path.join(self.d, "tests.json")
        with open(src, "w", encoding="utf-8") as fh:
            json.dump(pub, fh)
        self.assertEqual(prereg.main([src, "--out", self.out]), 0)
        self.all = os.path.join(self.d, "tests-all.json")
        with open(self.all, "w", encoding="utf-8") as fh:
            json.dump(pub + [{"id": f"own{i}"} for i in range(5)], fh)

    def tearDown(self):
        shutil.rmtree(self.d)

    def own(self):
        return prereg.main([self.all, "--own", "--out", self.out, "--changelog", self.cl])

    def test_adds_own_split_once(self):
        self.assertEqual(self.own(), 0)
        with open(self.out, encoding="utf-8") as fh:
            p = json.load(fh)
        self.assertEqual((len(p["own"]["SELECT"]), len(p["own"]["LOCK"])), (3, 2))
        self.assertEqual(sorted(p["own"]["SELECT"] + p["own"]["LOCK"]), [f"own{i}" for i in range(5)])
        self.assertEqual(self.own(), 2)

    def test_refuses_after_first_change(self):
        changelog.init(self.cl, "8", "10:00", "4/42", 42)
        changelog.add(self.cl, "8", "11:50", "deployed", "coach", "e", "c", "4/42", "8/42", 42, "none")
        self.assertEqual(self.own(), 2)

    def test_refuses_list_without_public_tests(self):
        with open(self.all, "w", encoding="utf-8") as fh:
            json.dump([{"id": "own1"}], fh)
        self.assertEqual(self.own(), 2)

    def test_initial_prereg_refuses_own_mixed_in(self):
        self.assertEqual(prereg.main([self.all, "--out", os.path.join(self.d, "p2.json")]), 2)


if __name__ == "__main__":
    unittest.main()
