import unittest

from tbcore.pairs import pair_steps
from tbcore.reader import Step


class PairTests(unittest.TestCase):
    def test_reordered(self):
        old = [Step(1, 4, 8), Step(2, 4, 2)]
        new = [Step(2, 4, 4), Step(1, 4, 1)]
        diff = pair_steps(old, new)
        self.assertEqual(diff["matched_samples"], 8)
        self.assertEqual(diff["slower"], 1)
        self.assertEqual(diff["faster"], 1)
        self.assertEqual(diff["unchanged"], 0)
        self.assertEqual(diff["total_seconds_saved"], 5)
        self.assertEqual(diff["aggregate_speedup"], 2)
        self.assertEqual(diff["median_speedup"], 4.25)
        self.assertEqual(diff["steps"][0]["step"], "2")
        self.assertEqual(diff["steps"][0]["change_seconds"], 2)

    def test_no_shared_ids(self):
        diff = pair_steps([Step(1, 2, 1)], [Step(2, 2, 1)])
        self.assertEqual(diff["matched"], 0)
        self.assertIsNone(diff["median_speedup"])
        self.assertIsNone(diff["aggregate_speedup"])
        self.assertEqual([r["reason"] for r in diff["unmatched"]], ["removed", "added"])

    def test_phase_partitions(self):
        rows = [Step(1, 2, 1, "a"), Step(1, 2, 1, "b")]
        diff = pair_steps(rows, rows)
        self.assertEqual(diff["unchanged"], 2)
        self.assertEqual(diff["unmatched"], [])

    def test_ignore_ambiguous_ids_on_either_side(self):
        one = [Step(1, 2, 1)]
        for old, new in [(one, one * 2), (one * 2, one), (one * 2, one * 2)]:
            diff = pair_steps(old, new)
            self.assertEqual(diff["matched"], 0)
            self.assertEqual(diff["unmatched"][0]["reason"], "duplicate")
            self.assertEqual(diff["unmatched"][0]["reference_rows"], len(old))
            self.assertEqual(diff["unmatched"][0]["candidate_rows"], len(new))

    def test_incompatible_batches(self):
        diff = pair_steps([Step(1, 2, 1)], [Step(1, 3, 1)])
        self.assertEqual(diff["matched_samples"], 0)
        self.assertEqual(diff["unmatched"][0]["reason"], "batch_size")

    def test_csv_identifiers(self):
        old = [Step("001", 2, 3), Step("1", 2, 1)]
        new = [Step(1, 2, 4)]
        diff = pair_steps(old, new)
        self.assertEqual(diff["matched"], 1)
        self.assertEqual(diff["unmatched"][0]["step"], "001")
        self.assertEqual(diff["total_seconds_saved"], -3)

    def test_tie_order_is_stable(self):
        old = [Step(2, 1, 1), Step(1, 1, 2)]
        new = [Step(1, 1, 3), Step(2, 1, 2)]
        diff = pair_steps(old, new)
        self.assertEqual([p["step"] for p in diff["steps"]], ["2", "1"])
