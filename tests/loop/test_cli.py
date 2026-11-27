"""coach.py: doctor | probe | init | run --until HH:MM | lock | freeze, each with --world fake|live and --check."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def cli(*args, env_extra=None):
    env = {k: v for k, v in os.environ.items() if k not in ("HAPPYROBOT_API_KEY", "ANTHROPIC_API_KEY")}
    env.update({"COACH_FAKE_IMPL": "stub", "COACH_LLM": "stub"})
    env.update(env_extra or {})
    return subprocess.run([sys.executable, "-I", str(ROOT / "coach.py"), *args], capture_output=True, text=True,
                          env=env, cwd=str(ROOT), timeout=60)


class CLI(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp()

    def run_ok(self, *args):
        r = cli(*args, "--world", "fake", "--check", "--state", self.state)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_every_command_has_world_and_check(self):
        for cmd in (["doctor"], ["probe"], ["init"], ["run", "--until", "14:15"], ["lock"], ["freeze"]):
            with self.subTest(cmd=cmd[0]):
                out = self.run_ok(*cmd)
                self.assertIn("world: fake", out)
                self.assertIn("check: no writes", out)

    def test_check_writes_nothing(self):
        for cmd in (["init"], ["run", "--until", "14:15"], ["lock"], ["freeze"], ["probe"]):
            self.run_ok(*cmd)
        self.assertEqual(os.listdir(self.state), [])

    def test_run_check_prints_the_plan(self):
        out = self.run_ok("run", "--until", "14:15", "--tau", "2")
        self.assertIn("tier B", out)
        self.assertIn("n_max 50", out)
        self.assertIn("cost:", out)
        self.assertIn("until 14:15", out)

    def test_freeze_check_prints_production(self):
        out = self.run_ok("freeze")
        prod = json.loads([ln for ln in out.splitlines() if ln.startswith("production: ")][0][len("production: "):])
        self.assertEqual(set(prod), {"main_id", "traffic", "experiment_active", "prompt_hash"})

    def test_probe_check_is_read_only(self):
        out = self.run_ok("probe")
        self.assertIn('"mode": "branches"', out)
        self.assertIn("mutating calls: 0", out)

    def test_init_without_check_writes_prereg(self):
        r = cli("init", "--world", "fake", "--state", self.state,
                env_extra={"COACH_LEDGER": os.path.join(self.state, "ledger.jsonl")})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("prereg_hash", r.stdout)
        self.assertTrue(os.listdir(self.state))

    def test_live_without_key_refuses_cleanly(self):
        for cmd in (["doctor"], ["probe"], ["init"], ["run", "--until", "14:15"], ["lock"], ["freeze"]):
            with self.subTest(cmd=cmd[0]):                                  # every command takes --world live
                r = cli(*cmd, "--world", "live", "--check", "--state", self.state)
                self.assertEqual(r.returncode, 2)
                self.assertIn("HAPPYROBOT_API_KEY", r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_run_until_format_is_checked(self):
        r = cli("run", "--until", "25:99", "--world", "fake", "--check", "--state", self.state)
        self.assertEqual(r.returncode, 2)

    def test_doctor_reports_environment(self):
        out = self.run_ok("doctor")
        for k in ("python", "disk", "ram", "claude cli", "assets", "world"):
            self.assertIn(k, out)
        self.assertIn("v0 required lines: OK", out)

    def test_doctor_fails_on_v0_missing_a_required_line(self):
        import argparse
        import contextlib
        import io
        from unittest import mock
        from coach.loop import cli as C, wiring
        from coach.stubs import StubAdapter
        pol = {"required_lines": ["This call may be recorded for quality purposes."]}
        buf = io.StringIO()
        with mock.patch.object(wiring, "_policy", return_value=(pol, "test")), contextlib.redirect_stdout(buf):
            rc = C.cmd_doctor(argparse.Namespace(world="fake"), StubAdapter(), "fake")
        self.assertEqual(rc, 1, buf.getvalue())
        self.assertIn("v0 required lines: FAIL v0 lacks required line", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
