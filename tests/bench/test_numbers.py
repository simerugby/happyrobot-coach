"""W9 (GAPS walkthrough): the README numbers block lives in its own engine-owned file, bench/NUMBERS.md,
generated from bench/results.tsv (latest row per benchmark id); --check exits 1 when it is stale."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bench import numbers, results  # noqa: E402

HEAD = "\t".join(results.FIELDS) + "\n"


def tsv(rows):
    return HEAD + "".join("\t".join(r) + "\n" for r in rows)


class Numbers(unittest.TestCase):
    def test_latest_row_per_id_sorted(self):
        text = numbers.render(tsv([
            ["B04", "2026-11-27T05:00:00Z", "a", "kept=70%", "kept>=80%", "FAIL"],
            ["B01", "2026-11-27T06:00:00Z", "a", "tests=39", "0 errors", "PASS"],
            ["B04", "2026-11-27T07:00:00Z", "b", "kept=81%", "kept>=80%", "PASS"]]))
        body = [ln for ln in text.splitlines() if ln.startswith("| B")]
        self.assertEqual([ln.split("|")[1].strip() for ln in body], ["B01", "B04"])
        self.assertIn("kept=81%", body[1])
        self.assertIn("PASS", body[1])
        self.assertNotIn("kept=70%", text)
        self.assertIn("generated", text.splitlines()[0])

    def test_pipes_in_cells_do_not_break_the_table(self):
        text = numbers.render(tsv([["B09", "t", "a", "a|b", "c|d", "FAIL"]]))
        row = [ln for ln in text.splitlines() if ln.startswith("| B09")][0]
        self.assertEqual(row.count("|") - row.count("\\|"), 7)     # 6 columns, 7 separators

    def test_write_then_check_and_stale_check(self):
        d = tempfile.mkdtemp()
        src, out = os.path.join(d, "results.tsv"), os.path.join(d, "NUMBERS.md")
        with open(src, "w", encoding="utf-8", newline="\n") as f:
            f.write(tsv([["B01", "t1", "a", "tests=39", "0 errors", "PASS"]]))
        numbers.write(src, out)
        self.assertEqual(numbers.check(src, out), 0)
        with open(src, "a", encoding="utf-8", newline="\n") as f:
            f.write("\t".join(["B02", "t2", "a", "tau=0.7", "tau>=0.6", "PASS"]) + "\n")
        self.assertEqual(numbers.check(src, out), 1)

    def test_repo_numbers_file_is_current(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bench", "numbers.py"), "--check"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
