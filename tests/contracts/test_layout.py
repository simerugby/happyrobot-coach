"""The L0 skeleton: every package and lane test dir exists, assets are vendored without caches."""
import importlib
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SUBPACKAGES = ("hr", "prompt", "sim", "score", "gate", "brain", "loop", "ledger")
LANE_TESTS = ("contracts", "hr", "prompt", "sim", "score", "gate", "brain", "loop", "ledger", "bench")


class Layout(unittest.TestCase):
    def test_packages_import(self):
        for p in ("coach", "coach.contracts", "coach.stubs", "coach.llm", "assets") + tuple(
                f"coach.{s}" for s in SUBPACKAGES):
            importlib.import_module(p)

    def test_lane_test_dirs(self):
        self.assertTrue((ROOT / "tests" / "__init__.py").is_file())
        for t in LANE_TESTS:
            self.assertTrue((ROOT / "tests" / t / "__init__.py").is_file(), t)

    def test_assets_vendored_without_results(self):
        for d, f in (("fake_hr", "fake.py"), ("buyers", "buyers.schema.json"), ("playbook", "invariants.json"),
                     ("playbook", "lint.py"), ("probe", "probe.py")):
            self.assertTrue((ROOT / "assets" / d / f).is_file(), f"{d}/{f}")
        # __pycache__ reappears on every import; .gitignore keeps it out of the repo (test_gitignore)
        junk = [p for p in (ROOT / "assets").rglob("*") if p.name in ("selftest_out", "probe_report.json", "PROBE.md")]
        self.assertEqual(junk, [])

    def test_fake_hr_imports_from_assets(self):
        from assets.fake_hr import FakeHappyRobot
        r = FakeHappyRobot(mode="branches").request("GET", "/workflows/")
        self.assertEqual(r.status, 200)

    def test_gitignore(self):
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").split()
        for pat in ("runs/", "__pycache__/", "*.pyc"):
            self.assertIn(pat, lines)


if __name__ == "__main__":
    unittest.main()
