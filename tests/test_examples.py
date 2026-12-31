"""Exercise the documented commands from outside the checkout."""

import csv
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "examples" / "before.csv"
AFTER = ROOT / "examples" / "after.jsonl"


class ExampleTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)

    def command(self, *args, status=0, stdin=None):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(ROOT / "timebug.py"),
                *map(str, args),
            ],
            cwd=self.cwd,
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc

    def test_plain_summary(self):
        data = json.loads(self.command(AFTER).stdout)
        self.assertEqual(data["samples"], 168)
        self.assertEqual(data["steps"], 8)
        self.assertAlmostEqual(data["total_seconds"], 4.8)
        self.assertAlmostEqual(data["samples_per_second"], 35)

    def test_compare_phases(self):
        result = self.command(AFTER, "--compare", BEFORE)
        data = json.loads(result.stdout)
        change = data["comparison"]
        self.assertTrue(change["overall"]["same_batch_sizes"])
        self.assertGreater(change["phases"]["train"]["throughput_ratio"], 1)
        self.assertLess(change["phases"]["eval"]["throughput_ratio"], 1)
        self.assertEqual(change["paired"]["matched"], 8)
        self.assertEqual(change["paired"]["slower"], 1)
        self.assertEqual(change["paired"]["steps"][0]["phase"], "eval")
        self.assertEqual(change["paired"]["steps"][0]["step"], "2")

    def test_html_round_trip(self):
        output = self.cwd / "run report.html"
        result = self.command(
            AFTER,
            "--compare",
            BEFORE,
            "--format",
            "html",
            "--window",
            2,
            "--title",
            "Training & evaluation",
            "-o",
            output,
        )
        self.assertEqual(result.stdout, "")
        html = output.read_text(encoding="utf-8")
        self.assertIn("Training &amp; evaluation", html)
        self.assertIn("Matched 8 steps", html)
        self.assertIn("Matched steps by extra time", html)
        self.assertEqual(html.count('<rect class="bar"'), 4)
        self.assertNotIn("Excluded step identifiers", html)
        self.assertNotIn("<script", html)

    def test_filter_and_gate(self):
        result = self.command(
            AFTER, "--phase", "train", "--skip", 1, "--min-rate", 45, "--max-p95", 0.5
        )
        data = json.loads(result.stdout)
        self.assertEqual(data["overall"]["samples"], 56)
        self.assertEqual(data["failures"], [])

    def test_csv_report_on_failure(self):
        result = self.command(AFTER, "--max-memory", 5, "--format", "csv", status=1)
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual([row["phase"] for row in rows], ["", "train", "eval"])
        self.assertIn("peak_gib", result.stderr)

    def test_pipe_and_file_agree(self):
        result = self.command(
            "-", "--input-format", "jsonl", stdin=AFTER.read_text(encoding="utf-8")
        )
        self.assertEqual(result.stdout, self.command(AFTER).stdout)

    def test_parse_failure_leaves_no_file(self):
        output = self.cwd / "bad.html"
        result = self.command(
            "-",
            "--input-format",
            "jsonl",
            "--format",
            "html",
            "-o",
            output,
            status=2,
            stdin='{"seconds":1,"n":2}\nbroken',
        )
        self.assertIn("line 2", result.stderr)
        self.assertFalse(output.exists())

    def test_missing_comparison(self):
        result = self.command(AFTER, "--compare", "missing.csv", status=2)
        self.assertIn("missing.csv", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
