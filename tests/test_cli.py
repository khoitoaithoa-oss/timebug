import csv
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tbcore.cli import main


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.attrs = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.extend(attrs)


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.log = self.folder / "current run.json"
        self.data = [
            {"phase": "load", "seconds": 2, "n": 1},
            {"phase": "run", "seconds": 1, "n": 4},
            {"phase": "run", "seconds": 4, "n": 4},
            {"phase": "run", "seconds": 1, "n": 4},
        ]
        self.log.write_text(json.dumps(self.data), encoding="utf-8")

    def invoke(self, *args, stdin="", status=0):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            patch("sys.stdin", io.StringIO(stdin)),
        ):
            try:
                actual = main(list(map(str, args)))
            except SystemExit as exc:
                actual = exc.code
        self.assertEqual(actual, status, stderr.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def test_compact_output(self):
        out, err = self.invoke(self.log)
        self.assertEqual(err, "")
        self.assertEqual(
            json.loads(out),
            {
                "samples": 13,
                "steps": 4,
                "total_seconds": 8,
                "samples_per_second": 13 / 8,
                "slowest_step": 3,
                "slowest_seconds": 4,
                "p95_seconds": 4,
            },
        )

    def test_stdin_json(self):
        out, _ = self.invoke("-", stdin=json.dumps(self.data))
        self.assertEqual(out, self.invoke(self.log)[0])

    def test_stdin_csv(self):
        out, _ = self.invoke(
            "-", "--input-format", "csv", stdin="n,milliseconds\n2,100"
        )
        self.assertEqual(json.loads(out)["samples_per_second"], 20)

    def test_details(self):
        out, _ = self.invoke(self.log, "--window", 3, "--details")
        parsed = json.loads(out)
        self.assertEqual(len(parsed["windows"]), 2)
        self.assertEqual(parsed["slow_steps"][0]["ratio"], 4)
        self.assertEqual(parsed["phases"]["run"]["steps"], 3)

    def test_phase_and_warmup(self):
        out, _ = self.invoke(self.log, "--phase", "run", "--skip", 1, "--limit", 1)
        self.assertEqual(json.loads(out)["slowest_step"], 3)

    def test_bad_options(self):
        for opt, val in [
            ("--limit", "0"),
            ("--skip", "-1"),
            ("--window", "0"),
            ("--phase", "missing"),
            ("--min-rate", "nan"),
            ("--max-p95", "-1"),
            ("--slow-factor", "inf"),
        ]:
            with self.subTest(option=opt):
                out, err = self.invoke(self.log, opt, val, status=2)
                self.assertFalse(out)
                self.assertIn("error", err)
                self.assertNotIn("Traceback", err)

    def test_compare_filters_both_inputs(self):
        ref = self.folder / "ref.csv"
        ref.write_text("phase,n,seconds\nload,1,1\nrun,4,2\nrun,4,8\nrun,4,2")
        out, _ = self.invoke(self.log, "--compare", ref, "--phase", "run")
        diff = json.loads(out)["comparison"]
        self.assertEqual(diff["overall"]["throughput_ratio"], 2)
        self.assertEqual(list(diff["phases"]), ["run"])

    def test_csv_requires_single_run(self):
        self.invoke(self.log, "--format", "csv", "--compare", self.log, status=2)

    def test_limit_failure_preserves_output(self):
        out, err = self.invoke(self.log, "--min-rate", 2, "--max-p95", 3, status=1)
        parsed = json.loads(out)
        self.assertEqual(len(parsed["failures"]), 2)
        self.assertIn("samples_per_second", err)
        self.assertIn("p95_seconds", err)

    def test_limit_success(self):
        out, err = self.invoke(self.log, "--max-p95", 4)
        self.assertEqual(json.loads(out)["failures"], [])
        self.assertEqual(err, "")

    def test_missing_input(self):
        _, err = self.invoke(self.folder / "absent.json", status=2)
        self.assertIn("absent.json", err)

    def test_existing_file_cannot_be_overwritten(self):
        before = self.log.read_bytes()
        self.invoke(self.log, "-o", self.log, status=2)
        self.assertEqual(self.log.read_bytes(), before)

    def test_csv_output(self):
        path = self.folder / "summary.csv"
        out, _ = self.invoke(self.log, "--format", "csv", "-o", path)
        self.assertEqual(out, "")
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["scope"] for r in rows], ["overall", "phase", "phase"])
        self.assertEqual(rows[1]["phase"], "load")
        self.assertEqual(rows[2]["samples"], "12")

    def test_csv_protects_formula_labels(self):
        for label in ["=1+2", "+3", "-10", " @test", "\t0"]:
            with self.subTest(label=label):
                item = dict(self.data[0], phase=label)
                out, _ = self.invoke("-", "--format", "csv", stdin=json.dumps([item]))
                rows = list(csv.DictReader(io.StringIO(out)))
                self.assertEqual(rows[1]["phase"], "'" + label)

    def test_html_escapes_text(self):
        payload = '</title><script>alert("x")</script><img src=x>'
        item = dict(self.data[0], phase=payload, step=payload)
        html, _ = self.invoke(
            "-",
            "--format",
            "html",
            "--title",
            payload,
            "--compare",
            self.log,
            stdin=json.dumps([item]),
        )
        tags = Tags()
        tags.feed(html)
        self.assertNotIn("script", tags.tags)
        self.assertNotIn("img", tags.tags)
        self.assertNotIn(payload, html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("Batch sizes", html)
        self.assertFalse(any(k in ("src", "href") for k, v in tags.attrs))

    def test_chart_window_count(self):
        html, _ = self.invoke(self.log, "--format", "html", "--window", 2)
        tags = Tags()
        tags.feed(html)
        self.assertEqual(tags.tags.count("rect"), 2)
        self.assertNotIn("Hardware measurements", html)
        self.assertIn("Slow steps", html)

    def test_html_limits_and_hardware(self):
        item = dict(self.data[0], watts=330, peak_gib=10)
        html, _ = self.invoke(
            "-",
            "--format",
            "html",
            "--max-memory",
            8,
            stdin=json.dumps([item]),
            status=1,
        )
        self.assertIn("Hardware measurements", html)
        self.assertIn("Failed limits", html)
        self.assertIn("peak_gib", html)
        self.assertIn("No steps met", html)
