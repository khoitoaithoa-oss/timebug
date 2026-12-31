import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from tbcore.reader import Step, from_json, load, read


class ReaderTests(unittest.TestCase):
    def test_supported_formats(self):
        inputs = {
            "json": '{"steps":[{"n":4,"seconds":0.5}]}',
            "jsonl": '\n{"n":4,"milliseconds":500}\n',
            "ndjson": '{"n":4,"seconds":0.5}',
            "csv": "n,seconds\n4,0.5\n",
        }
        for fmt, content in inputs.items():
            with self.subTest(fmt=fmt):
                self.assertEqual(load(StringIO(content), fmt), [Step(1, 4, 0.5)])

    def test_blank_lines_do_not_change_ids(self):
        stream = StringIO('\n{"n":2,"seconds":3}\n\n{"n":1,"seconds":2}')
        rows = load(stream, "jsonl")
        self.assertEqual([r.step for r in rows], [1, 2])

    def test_quoted_field_and_missing_metrics(self):
        rows = load(StringIO('phase,n,seconds,watts,gpu_pct\n"a,b",1,1,,0\n'), "csv")
        self.assertEqual(rows[0].phase, "a,b")
        self.assertIsNone(rows[0].watts)
        self.assertEqual(rows[0].gpu_pct, 0)

    def test_bad_csv(self):
        for sample in [
            "n,n,seconds\n2,1,2",
            "n,seconds\n2",
            "n,seconds\n1,2,3",
            "n,seconds\n2.5,1",
            "n,seconds\n1,NAN",
            "n,seconds\n1,",
        ]:
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                load(StringIO(sample), "csv")

    def test_bad_lines_refer_to_source(self):
        for line in ["[]", "{", "null", '{"n":1}']:
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, "line 3"):
                load(StringIO("\n\n" + line), "jsonl")

    def test_bom_and_case(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "test.CSV"
            file.write_text("n,seconds\n3,4", encoding="utf-8-sig")
            self.assertEqual(read(file)[0].rate, 0.75)

    def test_aliases(self):
        row = {
            "n": 2,
            "global_step": 20,
            "task_id": 2,
            "peak_allocated_GiB": 3.1,
            "seconds": 0.1,
        }
        self.assertEqual(from_json([row]), [Step(20, 2, 0.1, "2", peak_gib=3.1)])

    def test_rejects_bad_optional_values(self):
        for key, value in [
            ("gpu_pct", 101),
            ("watts", -1),
            ("peak_gib", False),
            ("step", ""),
            ("phase", True),
            ("milliseconds", 2),
        ]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                from_json([dict(n=2, seconds=1, **{key: value})])

    def test_empty_files(self):
        for fmt in ["json", "csv", "ndjson", "unknown"]:
            with self.subTest(fmt=fmt), self.assertRaises(ValueError):
                load(StringIO(""), fmt)
