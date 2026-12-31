"""Summarize step timings from a JSON log."""

import argparse
import json
import math
from pathlib import Path


def summarize(log):
    rows = log.get("steps") if isinstance(log, dict) else log
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a non-empty list of steps")

    durations = []
    samples = 0
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"row {index}: expected an object")
        seconds = row.get("seconds")
        if (
            type(seconds) not in (int, float)
            or not math.isfinite(seconds)
            or seconds <= 0
        ):
            raise ValueError(f"row {index}: seconds must be finite and positive")
        count = row.get("n")
        if type(count) is not int or count <= 0:
            raise ValueError(f"row {index}: n must be a positive integer")
        durations.append(seconds)
        samples += count

    total = math.fsum(durations)
    slowest = durations.index(max(durations))
    return {
        "steps": len(rows),
        "samples": samples,
        "total_seconds": total,
        "samples_per_second": samples / total,
        "p95_seconds": sorted(durations)[math.ceil(0.95 * len(rows)) - 1],
        "slowest_step": rows[slowest].get("step", slowest + 1),
        "slowest_seconds": durations[slowest],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path, help="JSON file containing step timings")
    args = parser.parse_args()
    try:
        log = json.loads(args.log.read_text(encoding="utf-8-sig"))
        print(json.dumps(summarize(log), indent=2, allow_nan=False))
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
