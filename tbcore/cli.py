"""Inspect timing logs, compare runs and enforce performance limits."""

import argparse
import csv
import io
import json
import sys
from pathlib import Path

from .analysis import analyze, check_limits, compare, select, summary
from .reader import load, read
from .render import html_report


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("log", help="input file or - for standard input")
    cli.add_argument(
        "--input-format",
        choices=["json", "jsonl", "ndjson", "csv"],
        help="override the file extension for the current run",
    )
    cli.add_argument("--format", choices=["json", "html", "csv"], default="json")
    cli.add_argument("-o", "--output", type=Path, help="write a new file")
    cli.add_argument("--title", default="Step timings", help="HTML report title")
    cli.add_argument(
        "--details", action="store_true", help="include phase and window data in JSON"
    )
    cli.add_argument(
        "--compare",
        type=Path,
        metavar="REFERENCE",
        help="compare with this baseline file",
    )
    filters = cli.add_argument_group("selection for both runs")
    filters.add_argument(
        "--phase", action="append", default=[], help="keep a phase (repeatable)"
    )
    filters.add_argument(
        "--skip", type=int, default=0, help="drop initial selected steps"
    )
    filters.add_argument(
        "--limit", type=int, help="keep at most this many subsequent steps"
    )
    stats = cli.add_argument_group("analysis")
    stats.add_argument(
        "--window", type=int, default=10, help="steps per throughput window"
    )
    stats.add_argument(
        "--slow-factor", type=float, default=2.0, help="multiple of peer median"
    )
    checks = cli.add_argument_group("limits on the current run (exit 1 on failure)")
    checks.add_argument("--min-rate", type=float, help="minimum samples per second")
    checks.add_argument("--max-p95", type=float, help="maximum p95 duration in seconds")
    checks.add_argument("--max-memory", type=float, help="maximum peak memory in GiB")
    return cli


def csv_report(report):
    """Emit one row per phase and one total row, with explicit scope."""
    buffer = io.StringIO(newline="")
    fields = [
        "scope",
        "phase",
        "steps",
        "samples",
        "total_seconds",
        "samples_per_second",
        "median_seconds",
        "p95_seconds",
        "p99_seconds",
        "slowest_seconds",
        "gpu_pct",
        "gpu_pct_seconds",
        "watts",
        "watts_seconds",
        "observed_wh",
        "peak_gib",
    ]
    writer = csv.DictWriter(
        buffer, fields, extrasaction="ignore", lineterminator="\r\n"
    )
    writer.writeheader()
    total = report["overall"]
    writer.writerow(dict(total, scope="overall", phase="", **total["telemetry"]))
    for phase, stats in report["phases"].items():
        # Keep spreadsheet software from treating user labels as formulas.
        if phase.lstrip().startswith(("=", "+", "-", "@")) or phase.startswith(
            ("\t", "\r", "\n")
        ):
            phase = "'" + phase
        writer.writerow(dict(stats, scope="phase", phase=phase, **stats["telemetry"]))
    return buffer.getvalue()


def execute(args, stdin):
    if args.format == "csv" and args.compare:
        raise ValueError("comparison requires JSON or HTML output")
    if args.log == "-":
        rows = load(stdin, args.input_format or "json")
    else:
        rows = read(Path(args.log), args.input_format)
    filters = {"phases": args.phase, "skip": args.skip, "limit": args.limit}
    selected = select(rows, **filters)
    limits = {
        "min_rate": args.min_rate,
        "max_p95": args.max_p95,
        "max_memory": args.max_memory,
    }
    has_limits = any(v is not None for v in limits.values())
    detailed = args.details or args.compare or has_limits or args.format != "json"
    if args.window < 1 or not 1 < args.slow_factor < float("inf"):
        raise ValueError(
            "expected positive window and finite slow factor greater than 1"
        )
    if not detailed:
        return json.dumps(summary(selected), indent=2, allow_nan=False) + "\n", []
    result = analyze(selected, window=args.window, factor=args.slow_factor)
    if args.compare:
        reference = select(read(args.compare), **filters)
        result["comparison"] = compare(reference, selected)
    failures = check_limits(result["overall"], **limits)
    if has_limits:
        result["failures"] = failures
    if args.format == "html":
        return html_report(result, args.title) + "\n", failures
    if args.format == "csv":
        return csv_report(result), failures
    return json.dumps(result, indent=2, allow_nan=False) + "\n", failures


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    try:
        text, failures = execute(args, sys.stdin)
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="") as dest:
                dest.write(text)
        else:
            sys.stdout.write(text.replace("\r\n", "\n"))
        for failure in failures:
            print(
                "failed limit:",
                failure["metric"],
                failure["direction"],
                failure["limit"],
                "observed",
                failure["observed"],
                file=sys.stderr,
            )
        return int(bool(failures))
    except (OSError, ValueError, OverflowError, csv.Error) as exc:
        cli.error(str(exc))
