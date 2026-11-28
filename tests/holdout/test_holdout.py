"""Held-out data stays out of git and comes back byte-identical from the local store (tools/holdout.py).

Always: no held-out path is tracked, each one is gitignored, and the list in tools/holdout.py covers every
file that names a non-TRAIN world in a transcript (the populations, the blind world, the recorded runs).
With the store (COACH_HOLDOUT or the default sibling path): `check` regenerates from the seed into a temp
dir and every file hash-matches the store; a planted defect (a wrong seed, a changed stored file) fails it.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import holdout  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "holdout.py")


def git(*args):
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True)


def run(*args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, "-I", TOOL, *args], capture_output=True, text=True, env=e, cwd=ROOT)


@unittest.skipIf(git("rev-parse", "--git-dir").returncode != 0, "not a git checkout")
class Untracked(unittest.TestCase):
    def test_no_held_path_is_tracked(self):
        tracked = [p for p in git("ls-files").stdout.splitlines() if holdout.is_held(p)]
        self.assertEqual(tracked, [], "held-out files in the index; next: git rm --cached <path>")

    def test_every_held_path_is_ignored(self):
        paths = holdout.held_paths()
        out = git("check-ignore", "--no-index", *paths).stdout.splitlines()
        self.assertEqual(sorted(set(paths) - set(out)), [])

    def test_list_covers_generated_and_stored(self):
        kinds = {holdout.kind_of(p) for p in holdout.held_paths()}
        self.assertEqual(kinds, {"generated", "stored"})
        for p in ("assets/buyers/populations/freight_carrier/ood.jsonl", "bench/blind/worlds.jsonl",
                  "bench/blind/build.py", "assets/buyers/sanity/live_run.json"):
            self.assertTrue(holdout.is_held(p), p)
        self.assertFalse(holdout.is_held("bench/blind/__init__.py"))   # the loader stays: bench imports it


STORE = holdout.find_store()


@unittest.skipIf(STORE is None, "no local held-out store on this machine (teammate clone): nothing to regenerate")
class Regenerates(unittest.TestCase):
    def test_check_passes(self):
        r = run("check", "--store", STORE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("check: OK", r.stdout)

    def _planted(self, mutate):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "store")
            shutil.copytree(STORE, bad)
            mutate(bad)
            return run("check", "--store", bad, "--no-tree")

    def test_wrong_seed_fails(self):
        def seed(bad):
            p = os.path.join(bad, "seeds.json")
            s = holdout.read_json(p)
            s["generator_seed"] += 1
            holdout.write_json(p, s)
        r = self._planted(seed)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("ood.jsonl", r.stdout)
        self.assertTrue(r.stdout.rstrip().splitlines()[-1].startswith("next: "))

    def test_changed_stored_file_fails(self):
        def edit(bad):
            with open(os.path.join(bad, "files", "bench", "blind", "build.py"), "a", encoding="utf-8") as f:
                f.write("\n# planted\n")
        r = self._planted(edit)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("bench/blind/build.py", r.stdout)


if __name__ == "__main__":
    unittest.main()
