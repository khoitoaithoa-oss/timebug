"""Timing statistics for batches of varying sizes."""

import math
from collections import defaultdict
from statistics import median, pstdev

from .pairs import pair_steps


def percentile(ordered, percent):
    """Nearest rank on an already sorted sample."""
    if not ordered or not 0 < percent <= 100:
        raise ValueError("expected observations and a percentile in (0, 100]")
    return ordered[math.ceil(len(ordered) * percent / 100) - 1]


def summary(rows):
    if not rows:
        raise ValueError("no steps selected")
    durations = sorted(r.seconds for r in rows)
    slowest = max(rows, key=lambda r: r.seconds)
    total = math.fsum(durations)
    samples = sum(r.n for r in rows)
    return {
        "steps": len(rows),
        "samples": samples,
        "total_seconds": total,
        "samples_per_second": samples / total,
        "p95_seconds": percentile(durations, 95),
        "slowest_step": slowest.step,
        "slowest_seconds": slowest.seconds,
    }


def telemetry(rows):
    """A missing power or utilization value contributes no observation time."""
    result = {}
    for field in ("gpu_pct", "watts"):
        measured = [r for r in rows if getattr(r, field) is not None]
        covered = math.fsum(r.seconds for r in measured)
        weighted = math.fsum(getattr(r, field) * r.seconds for r in measured)
        result[field + "_seconds"] = covered
        result[field] = weighted / covered if covered else None
        if field == "watts":
            result["observed_wh"] = weighted / 3600 if covered else None
    result["peak_gib"] = max(
        (r.peak_gib for r in rows if r.peak_gib is not None), default=None
    )
    return result


def describe(rows):
    result = summary(rows)
    values = sorted(r.seconds for r in rows)
    result.update(
        min_seconds=values[0],
        mean_seconds=result["total_seconds"] / len(rows),
        median_seconds=median(values),
        p90_seconds=percentile(values, 90),
        p99_seconds=percentile(values, 99),
        stdev_seconds=pstdev(values),
        telemetry=telemetry(rows),
    )
    return result


def select(rows, *, phases=(), skip=0, limit=None):
    """Apply phase selection before warmup removal, in source order."""
    if skip < 0 or (limit is not None and limit < 1):
        raise ValueError("skip must be nonnegative and limit must be positive")
    keep = set(phases)
    filtered = [r for r in rows if not keep or r.phase in keep]
    selected = filtered[skip : None if limit is None else skip + limit]
    if not selected:
        raise ValueError("no steps selected")
    return selected


def by_phase(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.phase].append(row)
    return grouped


def windows(rows, width):
    """Partition into non-overlapping windows, retaining the final partial one."""
    if width < 1:
        raise ValueError("window must be positive")
    for start in range(0, len(rows), width):
        batch = rows[start : start + width]
        yield dict(
            first_row=start + 1,
            last_row=start + len(batch),
            first_step=batch[0].step,
            last_step=batch[-1].step,
            **summary(batch),
        )


def slow_steps(rows, factor=2.0):
    """Compare only peers with the same phase and sample count."""
    if not math.isfinite(factor) or factor <= 1:
        raise ValueError("slow factor must be finite and greater than 1")
    groups = defaultdict(list)
    for row in rows:
        groups[row.phase, row.n].append(row.seconds)
    references = {
        key: median(values) for key, values in groups.items() if len(values) >= 3
    }
    flagged = []
    for index, row in enumerate(rows, 1):
        ref = references.get((row.phase, row.n))
        if ref is None or row.seconds < factor * ref:
            continue
        flagged.append(
            {
                "row": index,
                "step": row.step,
                "phase": row.phase,
                "n": row.n,
                "seconds": row.seconds,
                "peer_median": ref,
                "ratio": row.seconds / ref,
                "excess_seconds": row.seconds - ref,
            }
        )
    return sorted(flagged, key=lambda r: -r["excess_seconds"])


def analyze(rows, *, window=10, factor=2.0):
    return {
        "overall": describe(rows),
        "phases": {k: describe(v) for k, v in by_phase(rows).items()},
        "windows": list(windows(rows, window)),
        "slow_steps": slow_steps(rows, factor),
    }


def compare(reference, candidate):
    """Compare totals and report changes for phases common to both logs."""

    def changes(a, b):
        before = summary(a)
        after = summary(b)
        speed = after["samples_per_second"] / before["samples_per_second"]
        return {
            "reference": before,
            "candidate": after,
            "throughput_ratio": speed,
            "throughput_change_pct": (speed - 1) * 100,
            "p95_change_pct": (after["p95_seconds"] / before["p95_seconds"] - 1) * 100,
            "same_batch_sizes": [r.n for r in a] == [r.n for r in b],
        }

    a = by_phase(reference)
    b = by_phase(candidate)
    return {
        "overall": changes(reference, candidate),
        "paired": pair_steps(reference, candidate),
        "phases": {k: changes(a[k], b[k]) for k in a if k in b},
        "added": [k for k in b if k not in a],
        "removed": [k for k in a if k not in b],
    }


def check_limits(stats, *, min_rate=None, max_p95=None, max_memory=None):
    """An unavailable required metric fails the check."""
    failures = []
    for key, value, bound, direction in [
        ("samples_per_second", stats["samples_per_second"], min_rate, "min"),
        ("p95_seconds", stats["p95_seconds"], max_p95, "max"),
        ("peak_gib", stats["telemetry"]["peak_gib"], max_memory, "max"),
    ]:
        if bound is None:
            continue
        if not math.isfinite(bound) or bound < 0:
            raise ValueError(f"invalid limit for {key}")
        if value is None or (value < bound if direction == "min" else value > bound):
            failures.append(
                {
                    "metric": key,
                    "observed": value,
                    "limit": bound,
                    "direction": direction,
                }
            )
    return failures
