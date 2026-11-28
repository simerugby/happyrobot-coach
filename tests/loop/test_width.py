"""N11 width: the twin's host process cap from free RAM (NIGHT-PLAN width rule), and the platform E2E concurrency
from the environment, both read where coach.py run builds its simulators."""
import os
import unittest
from unittest import mock

from coach.loop import width, wiring

GB = 1024 ** 3


class Procs(unittest.TestCase):
    def test_procs_keep_load_at_target(self):
        # 16 GB host, 6 GB free: load 62.5%; at 80% load 2.8 GB more may go to claude, 225 MB each -> 12
        self.assertEqual(width.procs_for(6 * GB, 16 * GB), 12)
        n = width.procs_for(6 * GB, 16 * GB)
        self.assertLessEqual((16 * GB - 6 * GB + n * width.PER_PROC_MB * 2 ** 20) / (16 * GB), width.TARGET_LOAD)

    def test_procs_are_even_and_clamped(self):
        self.assertEqual(width.procs_for(15 * GB, 16 * GB), width.CEILING)
        self.assertEqual(width.procs_for(1 * GB, 16 * GB), width.FLOOR)        # over target: the floor, never 0
        self.assertEqual(width.procs_for(int(3.85 * GB), 16 * GB) % 2, 0)      # a conversation holds 2

    def test_env_wins_then_ram_then_default(self):
        with mock.patch.dict(os.environ, {"COACH_TWIN_PROCS": "10"}):
            self.assertEqual(width.twin_procs(ram=lambda: (1 * GB, 16 * GB)), (10, "COACH_TWIN_PROCS"))
        with mock.patch.dict(os.environ, {"COACH_TWIN_PROCS": "auto"}):
            self.assertEqual(width.twin_procs(ram=lambda: (6 * GB, 16 * GB))[0], 12)
        env = {k: v for k, v in os.environ.items() if k != "COACH_TWIN_PROCS"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(width.twin_procs(ram=lambda: None), (width.DEFAULT, "default (RAM unknown)"))
            self.assertEqual(width.twin_procs(ram=lambda: (6 * GB, 16 * GB))[1], "RAM: 6.0 of 16.0 GB free")
        with mock.patch.dict(os.environ, {"COACH_TWIN_PROCS": "many"}):
            self.assertEqual(width.twin_procs(ram=lambda: None)[0], width.DEFAULT)

    def test_ram_reads_this_host(self):
        got = width.ram()
        if got is not None:
            free, total = got
            self.assertTrue(0 < free <= total)


class Platform(unittest.TestCase):
    def test_platform_concurrency_from_env(self):
        with mock.patch.dict(os.environ, {"COACH_PLATFORM_CONCURRENCY": "20"}):
            self.assertEqual(wiring.platform_concurrency(), 20)
        for bad in ("0", "x", ""):
            with mock.patch.dict(os.environ, {"COACH_PLATFORM_CONCURRENCY": bad}):
                self.assertEqual(wiring.platform_concurrency(), wiring.PLATFORM_CONCURRENCY)

    def test_build_env_uses_it_and_caps_the_cli_twin(self):
        adapter, _ = wiring.build_adapter("fake")
        calls = []
        with mock.patch.dict(os.environ, {"COACH_PLATFORM_CONCURRENCY": "16", "COACH_LLM": "cli"}), \
                mock.patch.object(width, "install", lambda: calls.append(1) or (8, "test")):
            env = wiring.build_env("fake", adapter)
        self.assertEqual(env["platform"].concurrency, 16)
        self.assertEqual(calls, [1])
        self.assertIn("claude processes <= 8", env["label"])
        with mock.patch.dict(os.environ, {"COACH_LLM": "stub"}), \
                mock.patch.object(width, "install", lambda: calls.append(2) or (8, "test")):
            wiring.build_env("fake", adapter)
        self.assertEqual(calls, [1])                                         # stub: no claude process to cap


if __name__ == "__main__":
    unittest.main()
