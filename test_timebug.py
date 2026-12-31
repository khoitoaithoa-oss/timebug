import unittest

from timebug import summarize


class TimingTests(unittest.TestCase):
    def test_partial_batch_uses_total_samples_over_total_time(self):
        rows = [
            {"step": 62, "n": 16, "seconds": 2},
            {"step": 63, "n": 8, "seconds": 0.5},
        ]
        summary = summarize({"steps": rows})
        self.assertEqual(summary["samples_per_second"], 9.6)
        self.assertEqual(summary["slowest_step"], 62)
        self.assertEqual(summary["samples"], 24)

    def test_nearest_rank_and_first_tied_row(self):
        rows = [{"seconds": i, "n": 1} for i in range(1, 21)]
        self.assertEqual(summarize(rows)["p95_seconds"], 19)
        self.assertEqual(summarize(rows * 2)["slowest_step"], 20)

    def test_invalid_rows_are_rejected(self):
        for bad in [None, {}, [], {"steps": []}, [None], [{}]]:
            with self.subTest(log=bad), self.assertRaises(ValueError):
                summarize(bad)
        for field, value in [
            ("n", True),
            ("n", 1.5),
            ("n", 0),
            ("seconds", -1),
            ("seconds", float("nan")),
            ("seconds", float("inf")),
            ("seconds", False),
            ("seconds", 0),
        ]:
            bad = {"n": 1, "seconds": 1}
            bad[field] = value
            with self.subTest(row=bad), self.assertRaisesRegex(ValueError, "row 2"):
                summarize([{"n": 1, "seconds": 1}, bad])


if __name__ == "__main__":
    unittest.main()
