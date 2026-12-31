"""Parse local logs into immutable, ordered observations."""

import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO


@dataclass(frozen=True)
class Step:
    step: str | int
    n: int
    seconds: float
    phase: str = "default"
    gpu_pct: float | None = None
    watts: float | None = None
    peak_gib: float | None = None

    @property
    def rate(self):
        return self.n / self.seconds


def number(value, field, *, allow_zero=False):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"invalid {field}: {value}")
    return float(value)


def identifier(value, field):
    if type(value) is int or (isinstance(value, str) and value.strip()):
        return value
    raise ValueError(f"{field} must be an integer or nonempty string")


def parse(row, index):
    if not isinstance(row, dict):
        raise TypeError("expected an object")
    step = identifier(row.get("step", row.get("global_step", index)), "step")
    phase = str(identifier(row.get("phase", row.get("task_id", "default")), "phase"))
    n = row.get("n")
    if type(n) is not int or n < 1:
        raise ValueError("n must be a positive integer")
    if "seconds" in row and "milliseconds" in row:
        raise ValueError("use only one duration unit")
    if "milliseconds" in row:
        seconds = number(row["milliseconds"], "milliseconds") / 1000
    else:
        seconds = number(row.get("seconds"), "seconds")
    if not seconds or not math.isfinite(n / seconds):
        raise ValueError("rate exceeds numeric range")

    def optional(key, alias=None):
        value = row.get(key, row.get(alias) if alias else None)
        if value is None:
            return None
        return number(value, key, allow_zero=True)

    gpu = optional("gpu_pct")
    if gpu is not None and gpu > 100:
        raise ValueError("gpu_pct exceeds 100")
    return Step(
        step,
        n,
        seconds,
        phase,
        gpu,
        optional("watts"),
        optional("peak_gib", "peak_allocated_GiB"),
    )


def checked(row, index, location):
    try:
        return parse(row, index)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{location}: {exc}") from exc


def from_json(data):
    rows = data.get("steps") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a non-empty list of steps")
    return [checked(row, i, f"row {i}") for i, row in enumerate(rows, 1)]


def json_lines(stream):
    index = 0
    for line_no, line in enumerate(stream, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {line_no}: {exc.msg}") from exc
        index += 1
        yield checked(row, index, f"line {line_no}")


def csv_rows(stream):
    reader = csv.DictReader(stream, strict=True)
    fields = reader.fieldnames
    if not fields or len(set(fields)) != len(fields):
        raise ValueError("missing or duplicate CSV header")
    for index, row in enumerate(reader, 1):
        if None in row or None in row.values():
            raise ValueError(f"line {reader.line_num}: unexpected number of columns")
        row = {k: v for k, v in row.items() if v.strip()}
        for key, cast in (
            ("n", int),
            ("seconds", float),
            ("milliseconds", float),
            ("gpu_pct", float),
            ("watts", float),
            ("peak_gib", float),
            ("peak_allocated_GiB", float),
        ):
            if key in row:
                try:
                    row[key] = cast(row[key])
                except ValueError as exc:
                    raise ValueError(f"line {reader.line_num}: invalid {key}") from exc
        yield checked(row, index, f"line {reader.line_num}")


def load(stream: TextIO, fmt: str):
    if fmt == "json":
        return from_json(json.load(stream))
    if fmt in ("jsonl", "ndjson"):
        rows = list(json_lines(stream))
    elif fmt == "csv":
        rows = list(csv_rows(stream))
    else:
        raise ValueError(f"unknown input format {fmt!r}")
    if not rows:
        raise ValueError("empty log")
    return rows


def read(path: Path, fmt=None):
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return load(stream, fmt or path.suffix.lower()[1:] or "json")
    except (ValueError, csv.Error, OverflowError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
