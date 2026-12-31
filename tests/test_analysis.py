import unittest
from tbcore.reader import Step
from tbcore.analysis import (
    analyze,
    check_limits,
    compare,
    describe,
    percentile,
    select,
    slow_steps,
    telemetry,
    windows,
)


def series(*durations, phase="train", size=10):
    return [Step(i, size, t, phase) for i, t in enumerate(durations, 1)]


class DistributionTests(unittest.TestCase):
    def test_nearest_rank(self):
        values = list(range(1, 101))
        for p, expected in [(1, 1), (50, 50), (95, 95), (99.1, 100), (100, 100)]:
            with self.subTest(percent=p):
                self.assertEqual(percentile(values, p), expected)

    def test_invalid_percentiles(self):
        for p in [-1, 0, 101, float("nan")]:
            with self.assertRaises(ValueError):
                percentile([1], p)
        with self.assertRaises(ValueError):
            percentile([], 50)

    def test_median_is_not_nearest_rank(self):
        stats = describe(series(3, 1, 2, 4))
        self.assertEqual(stats["median_seconds"], 2.5)
        self.assertEqual(stats["min_seconds"], 1)
        self.assertEqual(stats["slowest_step"], 4)
        self.assertAlmostEqual(stats["stdev_seconds"], 1.25**0.5)

    def test_single_step(self):
        stats = describe(series(4))
        self.assertEqual(stats["p99_seconds"], 4)
        self.assertEqual(stats["stdev_seconds"], 0)

    def test_missing_telemetry_is_distinct_from_zero(self):
        stats = telemetry(series(1, 2))
        self.assertIsNone(stats["watts"])
        self.assertIsNone(stats["observed_wh"])
        self.assertIsNone(stats["peak_gib"])
        self.assertEqual(stats["watts_seconds"], 0)

    def test_time_weighted_measurements(self):
        rows = [
            Step(1, 2, 1, gpu_pct=0, watts=100, peak_gib=4),
            Step(2, 2, 3, gpu_pct=100, watts=200, peak_gib=3),
            Step(3, 2, 4, gpu_pct=50),
        ]
        stats = telemetry(rows)
        self.assertEqual(stats["watts"], 175)
        self.assertEqual(stats["gpu_pct"], 62.5)
        self.assertEqual(stats["watts_seconds"], 4)
        self.assertEqual(stats["gpu_pct_seconds"], 8)
        self.assertEqual(stats["peak_gib"], 4)
        self.assertAlmostEqual(stats["observed_wh"], 700 / 3600)


class GroupTests(unittest.TestCase):
    def test_selection_order(self):
        rows = series(1, 2) + series(3, 4, 5, phase="eval")
        self.assertEqual(select(rows, phases=["eval"], skip=1, limit=1), rows[3:4])
        self.assertEqual(len(rows), 5)

    def test_reject_empty_selection(self):
        for args in [
            dict(skip=-1),
            dict(skip=1),
            dict(limit=0),
            dict(phases=["absent"]),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                select(series(1), **args)

    def test_last_window(self):
        chunks = list(windows(series(1, 2, 3, 4, 5), 2))
        self.assertEqual([c["samples"] for c in chunks], [20, 20, 10])
        self.assertEqual(chunks[-1]["first_row"], 5)
        self.assertEqual(chunks[-1]["last_row"], 5)
        self.assertEqual(chunks[0]["total_seconds"], 3)

    def test_invalid_window(self):
        with self.assertRaises(ValueError):
            list(windows(series(1), 0))

    def test_partial_batches_and_separate_phases(self):
        rows = series(1, 2, 4) + series(9, phase="eval") + series(8, size=1)
        result = analyze(rows)
        self.assertEqual(list(result["phases"]), ["train", "eval"])
        self.assertEqual(result["overall"]["samples"], 41)
        self.assertEqual(len(result["slow_steps"]), 1)
        slow = result["slow_steps"][0]
        self.assertEqual(slow["row"], 3)
        self.assertEqual(slow["peer_median"], 2)
        self.assertEqual(slow["excess_seconds"], 2)

    def test_slow_steps_sorted_by_extra_time(self):
        rows = series(1, 1, 4, 1, 8, 1)
        self.assertEqual([s["step"] for s in slow_steps(rows)], [5, 3])

    def test_invalid_factor(self):
        for value in [1, 0, float("inf"), float("nan")]:
            with self.assertRaises(ValueError):
                slow_steps(series(1), value)


class ComparisonTests(unittest.TestCase):
    def test_throughput_and_latency_have_opposite_signs(self):
        result = compare(series(2, 4), series(1, 2))["overall"]
        self.assertEqual(result["throughput_ratio"], 2)
        self.assertEqual(result["throughput_change_pct"], 100)
        self.assertEqual(result["p95_change_pct"], -50)
        self.assertTrue(result["same_batch_sizes"])

    def test_phase_coverage(self):
        before = series(1) + series(2, phase="old")
        after = series(1, size=8) + series(4, phase="new")
        diff = compare(before, after)
        self.assertEqual(diff["removed"], ["old"])
        self.assertEqual(diff["added"], ["new"])
        self.assertEqual(list(diff["phases"]), ["train"])
        self.assertFalse(diff["overall"]["same_batch_sizes"])

    def test_limits_are_inclusive(self):
        stats = describe([Step(1, 10, 2, peak_gib=4)])
        self.assertEqual(check_limits(stats, min_rate=5, max_p95=2, max_memory=4), [])

    def test_reports_all_failures(self):
        failures = check_limits(
            describe(series(3)), min_rate=10, max_p95=1, max_memory=4
        )
        self.assertEqual(len(failures), 3)
        self.assertIsNone(failures[-1]["observed"])

    def test_reject_invalid_limits(self):
        for v in [-1, float("nan"), float("inf")]:
            with self.assertRaises(ValueError):
                check_limits(describe(series(1)), max_memory=v)
