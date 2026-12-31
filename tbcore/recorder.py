"""Record completed batch timings to JSON Lines without a runtime dependency."""

import json
import math
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TextIO

from .reader import Step, parse


@dataclass
class Measurements:
    """Optional readings for one step. The caller supplies time averages."""

    gpu_pct: float | None = None
    watts: float | None = None
    peak_gib: float | None = None


class Recorder:
    """Single-writer recorder. Use separate instances for independent streams."""

    def __init__(
        self,
        stream: TextIO,
        *,
        clock: Callable[[], float] = time.perf_counter,
        synchronize: Callable[[], None] | None = None,
        flush=True,
    ):
        self._stream = stream
        self._clock = clock
        self._synchronize = synchronize
        self._flush = flush
        self._count = 0
        self._busy = False

    @property
    def count(self):
        return self._count

    @classmethod
    @contextmanager
    def create(cls, path, **kwargs):
        """Open a new UTF-8 log. Never truncate an existing file."""
        with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
            yield cls(stream, **kwargs)

    def _sync(self):
        if self._synchronize is not None:
            self._synchronize()

    def _write(self, row):
        step = parse(row, self.count + 1)
        values = {k: v for k, v in asdict(step).items() if v is not None}
        line = json.dumps(values, ensure_ascii=False, allow_nan=False)
        self._stream.write(line + "\n")
        if self._flush:
            self._stream.flush()
        self._count += 1
        return step

    def _ensure_idle(self):
        if self._busy:
            raise RuntimeError("overlapping steps on one recorder are not supported")

    def record(
        self,
        seconds: float,
        *,
        n: int = 1,
        phase="default",
        step=None,
        metrics: Measurements | None = None,
    ) -> Step:
        """Write a duration obtained from an external timer."""
        self._ensure_idle()
        row = {"seconds": seconds, "n": n, "phase": phase}
        if step is not None:
            row["step"] = step
        if metrics is not None:
            row.update(asdict(metrics))
        return self._write(row)

    @contextmanager
    def measure(self, *, n=1, phase="default", step=None):
        """Measure a successful block. Do not emit a partial step on failure."""
        self._ensure_idle()
        row = {"n": n, "phase": phase}
        if step is not None:
            row["step"] = step
        # Fail fast on invalid identifiers and sizes before doing expensive work.
        parse({**row, "seconds": 1}, self.count + 1)
        metrics = Measurements()
        self._busy = True
        try:
            self._sync()
            start = self._clock()
            yield metrics
            self._sync()
            elapsed = self._clock() - start
            if not math.isfinite(elapsed) or elapsed <= 0:
                raise ValueError("timer did not advance by a finite positive duration")
            self._write({**row, "seconds": elapsed, **asdict(metrics)})
        finally:
            self._busy = False

    def batch_map(self, fn, items, *, batch_size, phase="default"):
        """Yield one result per batch, consuming the iterable only on demand."""
        from itertools import islice

        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        source = iter(items)
        while batch := list(islice(source, batch_size)):
            with self.measure(n=len(batch), phase=phase):
                result = fn(batch)
            yield result
