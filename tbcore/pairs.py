"""Pair unambiguous observations by phase and step identifier."""

from collections import defaultdict
from math import fsum
from statistics import median


def index_steps(rows):
    grouped = defaultdict(list)
    for row in rows:
        # CSV fields are text. Preserve zero padding but match "1" to JSON 1.
        grouped[row.phase, str(row.step)].append(row)
    return grouped


def pair_steps(reference, candidate):
    old = index_steps(reference)
    new = index_steps(candidate)
    unmatched = []
    pairs = []
    for phase, step in dict.fromkeys([*old, *new]):
        key = (phase, step)
        before = old.get(key, [])
        after = new.get(key, [])
        if len(before) > 1 or len(after) > 1:
            reason = "duplicate"
        elif not before:
            reason = "added"
        elif not after:
            reason = "removed"
        elif before[0].n != after[0].n:
            reason = "batch_size"
        else:
            a, b = before[0], after[0]
            pairs.append(
                {
                    "phase": phase,
                    "step": step,
                    "n": a.n,
                    "before": a.seconds,
                    "after": b.seconds,
                    "change_seconds": b.seconds - a.seconds,
                    "speedup": a.seconds / b.seconds,
                }
            )
            continue
        unmatched.append(
            {
                "phase": phase,
                "step": step,
                "reason": reason,
                "reference_rows": len(before),
                "candidate_rows": len(after),
            }
        )
    baseline = fsum(p["before"] for p in pairs)
    current = fsum(p["after"] for p in pairs)
    return {
        "matched": len(pairs),
        "matched_samples": sum(p["n"] for p in pairs),
        "faster": sum(p["change_seconds"] < 0 for p in pairs),
        "slower": sum(p["change_seconds"] > 0 for p in pairs),
        "unchanged": sum(p["change_seconds"] == 0 for p in pairs),
        "total_seconds_saved": baseline - current,
        "aggregate_speedup": baseline / current if current else None,
        "median_speedup": median(p["speedup"] for p in pairs) if pairs else None,
        "unmatched": unmatched,
        "steps": sorted(pairs, key=lambda p: -p["change_seconds"]),
    }
