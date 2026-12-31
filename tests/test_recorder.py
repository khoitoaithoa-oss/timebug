import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from tbcore.analysis import summary
from tbcore.reader import load, read
from tbcore.recorder import Measurements, Recorder


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.buf = io.StringIO()
        self.clock = Mock(side_effect=[1.0, 1.5, 2.0, 2.25, 3.0, 5.0])
        self.rec = Recorder(self.buf, clock=self.clock)

    def rows(self):
        self.buf.seek(0)
        return load(self.buf, "jsonl")

    def test_records_complete_steps(self):
        with self.rec.measure(n=4, phase="encode") as m:
            m.watts = 123
            m.peak_gib = 4
        with self.rec.measure(step="last"):
            pass
        rows = self.rows()
        self.assertEqual([r.seconds for r in rows], [0.5, 0.25])
        self.assertEqual([r.step for r in rows], [1, "last"])
        self.assertEqual(rows[0].watts, 123)
        self.assertEqual(rows[0].phase, "encode")
        self.assertIsNone(rows[1].watts)

    def test_failed_batch_does_not_count(self):
        with self.assertRaisesRegex(RuntimeError, "failed"), self.rec.measure():
            raise RuntimeError("failed")
        self.assertEqual(self.rec.count, 0)
        self.assertEqual(self.buf.getvalue(), "")
        self.rec.record(1)
        self.assertEqual(self.rows()[0].step, 1)

    def test_sync_precedes_both_timestamps(self):
        events = []

        def sync():
            events.append("sync")

        def clock():
            events.append("clock")
            return len(events)

        rec = Recorder(self.buf, clock=clock, synchronize=sync)
        with rec.measure():
            events.append("work")
        self.assertEqual(events, ["sync", "clock", "work", "sync", "clock"])
        self.assertEqual(self.rows()[0].seconds, 3)

    def test_sync_failure_leaves_recorder_usable(self):
        sync = Mock(side_effect=[None, RuntimeError("device")])
        rec = Recorder(self.buf, clock=self.clock, synchronize=sync)
        with self.assertRaisesRegex(RuntimeError, "device"), rec.measure():
            pass
        self.assertEqual(rec.count, 0)
        self.assertEqual(rec.record(2).step, 1)

    def test_reject_overlapping_events(self):
        with self.rec.measure():
            with self.assertRaises(RuntimeError):
                self.rec.record(1)
            with self.assertRaises(RuntimeError), self.rec.measure():
                self.fail("nested work started")
        self.assertEqual(self.rec.count, 1)

    def test_invalid_batch_does_not_run(self):
        for size in [0, -2, True, 1.5]:
            with self.assertRaises(ValueError), self.rec.measure(n=size):
                self.fail("invalid work started")
        self.clock.assert_not_called()

    def test_nonpositive_or_nonfinite_elapsed(self):
        for end in [0, 1, float("nan"), float("inf")]:
            clock = Mock(side_effect=[1, end])
            with (
                self.assertRaises(ValueError),
                Recorder(self.buf, clock=clock).measure(),
            ):
                pass
        self.assertEqual(self.buf.getvalue(), "")

    def test_metrics_validated_before_write(self):
        with self.assertRaises(ValueError), self.rec.measure() as m:
            m.gpu_pct = 200
        self.assertEqual(self.rec.count, 0)
        self.assertEqual(self.buf.getvalue(), "")

    def test_external_measurements(self):
        item = self.rec.record(0.75, n=3, metrics=Measurements(watts=0))
        self.assertEqual(item.rate, 4)
        self.assertEqual(
            json.loads(self.buf.getvalue()),
            {"n": 3, "seconds": 0.75, "step": 1, "phase": "default", "watts": 0},
        )
        self.clock.assert_not_called()

    def test_partial_batch(self):
        results = list(self.rec.batch_map(sum, range(5), batch_size=2))
        self.assertEqual(results, [1, 5, 4])
        rows = self.rows()
        self.assertEqual([r.n for r in rows], [2, 2, 1])
        self.assertAlmostEqual(summary(rows)["samples_per_second"], 5 / 2.75)

    def test_lazy_source(self):
        source = iter(range(5))
        generator = self.rec.batch_map(sum, source, batch_size=2)
        self.assertEqual(self.rec.count, 0)
        self.assertEqual(next(generator), 1)
        self.assertEqual(self.rec.count, 1)
        generator.close()
        self.assertEqual(list(source), [2, 3, 4])

    def test_empty_source(self):
        self.assertEqual(list(self.rec.batch_map(sum, [], batch_size=1)), [])
        self.assertEqual(self.rec.count, 0)

    def test_batch_size_validation(self):
        with self.assertRaises(ValueError):
            list(self.rec.batch_map(sum, range(5), batch_size=False))

    def test_file_round_trip(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "timings.jsonl"
            with Recorder.create(p) as rec:
                rec.record(1, phase="推理")
                self.assertEqual(read(p)[0].phase, "推理")
            with self.assertRaises(FileExistsError), Recorder.create(p):
                self.fail("overwriting existing file")
            self.assertEqual(len(read(p)), 1)

    def test_stream_owned_by_caller(self):
        self.rec.record(1)
        self.assertFalse(self.buf.closed)

    def test_flush_can_be_disabled(self):
        stream = Mock()
        Recorder(stream, flush=False).record(1)
        stream.write.assert_called_once()
        stream.flush.assert_not_called()
