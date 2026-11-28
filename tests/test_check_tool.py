"""tools/check.py: the tiers add up to the suite, lint catches a seeded defect, the slow tier reports from the background."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("coach_check_tool", os.path.join(ROOT, "tools", "check.py"))
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


def _tiny():
    """One passing test, defined inside a function so discovery never collects it."""
    class Tiny(unittest.TestCase):
        def test_one(self):
            pass
    return Tiny("test_one")


class TestSplit(unittest.TestCase):
    def test_partition_and_stale(self):
        ids = ["tests.a.test_x.T.test_1", "tests.a.test_x.T.test_2", "tests.a.test_xy.T.test_1", "tests.b.test_z.U.test_1"]
        fast, slow, stale = check.split(ids, ["tests.a.test_x", "tests.gone"])
        self.assertEqual(slow, ids[:2])
        self.assertEqual(fast, ids[2:])  # a module prefix never matches a longer module name
        self.assertEqual(stale, ["tests.gone"])

    def test_tier_file_covers_the_suite(self):
        with open(check.TIERS, encoding="utf-8") as f:
            slow = json.load(f)["slow"]
        for prefix, row in slow.items():
            self.assertIsInstance(row.get("s"), (int, float), prefix)
            self.assertTrue(row.get("why"), prefix)
        ids = [t.id() for t in check.discover()]
        fast, slow_ids, stale = check.split(ids, slow)
        self.assertEqual(stale, [])
        self.assertEqual(sorted(fast + slow_ids), sorted(ids))
        self.assertFalse(set(fast) & set(slow_ids))
        self.assertTrue(slow_ids)
        self.assertIn(self.id(), fast)  # this file runs on every change


class TestShards(unittest.TestCase):
    def test_classes_stay_whole_and_time_balances(self):
        ids = ["m.A.t1", "m.A.t2", "m.B.t1", "m.C.t1", "m.C.t2", "m.C.t3"]
        times = {"m.A.t1": 9.0, "m.A.t2": 1.0, "m.B.t1": 0.1, "m.C.t1": 0.1, "m.C.t2": 0.1, "m.C.t3": 0.1}
        got = check.shards(ids, 2, times)
        self.assertEqual(sorted(sorted(s) for s in got), [["m.A.t1", "m.A.t2"], ["m.B.t1", "m.C.t1", "m.C.t2", "m.C.t3"]])
        self.assertEqual(sorted(i for s in got for i in s), sorted(ids))
        self.assertEqual(len(check.shards(ids, 16)), 3)  # never more shards than classes

    def test_import_failure_is_one_erroring_test(self):
        tests = check.load_ids(["unittest.loader._FailedTest.tests.no_such_module_n2"])
        self.assertEqual(len(tests), 1)
        r = unittest.TestResult()
        tests[0].run(r)
        self.assertEqual(len(r.errors), 1)


class TestLint(unittest.TestCase):
    def _tree(self, d, body):
        with open(os.path.join(ROOT, "ruff.toml"), encoding="utf-8") as f:
            cfg = f.read()
        with open(os.path.join(d, "ruff.toml"), "w", encoding="utf-8") as f:
            f.write(cfg)
        with open(os.path.join(d, "m.py"), "w", encoding="utf-8") as f:
            f.write(body)

    @unittest.skipUnless(check.shutil.which("ruff"), "ruff not installed")
    def test_ruff_catches_a_seeded_defect(self):
        with tempfile.TemporaryDirectory() as d:
            self._tree(d, "import os\nprint(undefined_name)\n")
            fails = check.lint(d)
        self.assertEqual(len(fails), 1)
        self.assertIn("ruff", fails[0])
        self.assertIn("next:", fails[0])

    @unittest.skipUnless(check.shutil.which("ruff"), "ruff not installed")
    def test_house_style_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self._tree(d, "import os, sys\nif os: sys.exit(0); x = 1\nf = lambda l: l\n")
            self.assertEqual(check.lint(d), [])

    def test_oxlint_runs_only_on_typescript(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(check.ts_files(d), [])
            os.makedirs(os.path.join(d, "web"))
            open(os.path.join(d, "web", "app.ts"), "w").close()
            self.assertEqual(check.ts_files(d), [os.path.join("web", "app.ts")])
            cmd = check.oxlint_cmd(["web/app.ts"], d)
        self.assertEqual(cmd[1:4], ["--yes", "oxlint@1.93.0", "-c"])
        self.assertEqual(cmd[4], os.path.join(d, ".oxlintrc.json"))
        self.assertTrue(os.path.exists(os.path.join(ROOT, ".oxlintrc.json")))


class TestSlowTier(unittest.TestCase):
    def test_background_launch_writes_log_and_done_line(self):
        script = ("import sys; d = sys.argv[sys.argv.index('--done') + 1]; print('child ran');"
                  "open(d, 'w').write('slow PASS exit=0\\n')")
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "slow.done"), "w").write("old run\n")
            t0 = time.perf_counter()
            pid, log, done = check.launch_background([sys.executable, "-c", script], d)
            self.assertLess(time.perf_counter() - t0, 5)  # returns without waiting for the child
            while not os.path.exists(done) or os.path.getsize(done) == 0:
                self.assertLess(time.perf_counter() - t0, 20, "background child never wrote its done line")
                time.sleep(0.1)
            time.sleep(0.2)
            with open(done) as f:
                self.assertEqual(f.read(), "slow PASS exit=0\n")
            with open(log) as f:
                self.assertIn("child ran", f.read())

    def test_slow_fg_runs_only_slow_tests_and_reports(self):
        tests = [_tiny()]
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(check, "discover", return_value=tests), \
                mock.patch.object(check, "load_tiers", return_value={tests[0].id(): {"s": 0, "why": "x"}}):
            done = os.path.join(d, "slow.done")
            code = check.slow_fg(done_path=done, log_path="L", stream=open(os.devnull, "w"))
            with open(done) as f:
                line = f.read()
        self.assertEqual(code, 0)
        self.assertTrue(line.startswith("slow PASS exit=0 tests=1 failures=0 errors=0 skipped=0 wall="), line)
        self.assertIn(" log=L at=", line)

    def test_stale_prefix_fails_slow(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(check, "discover", return_value=[_tiny()]), \
                mock.patch.object(check, "load_tiers", return_value={"tests.gone": {"s": 1, "why": "x"}}):
            done = os.path.join(d, "slow.done")
            with mock.patch("sys.stderr", new=open(os.devnull, "w")):
                self.assertEqual(check.slow_fg(done_path=done, log_path="L"), 1)
            with open(done) as f:
                self.assertTrue(f.read().startswith("slow FAIL exit=1 stale=tests.gone"))


    def test_a_crash_still_writes_the_done_line(self):
        with tempfile.TemporaryDirectory() as d,                 mock.patch.object(check, "discover", side_effect=RuntimeError("boom")):
            done = os.path.join(d, "slow.done")
            with self.assertRaises(RuntimeError):
                check.slow_fg(done_path=done, log_path="L")
            with open(done) as f:
                self.assertTrue(f.read().startswith("slow FAIL exit=1 crashed log=L at="))


class TestCli(unittest.TestCase):
    def test_bad_tier_is_usage_error(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", "check.py"), "medium"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
