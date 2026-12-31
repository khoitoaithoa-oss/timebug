"""Render a self-contained, script-free HTML report."""

from html import escape

STYLE = """
:root {
  color-scheme: light dark;
  --bg: #f4f6fa;
  --paper: white;
  --text: #16263e;
  --hint: #485e77;
  --line: #d4dee9;
  --accent: #006958;
  --warning: #983714;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #111923;
    --paper: #192534;
    --text: #edf1f6;
    --hint: #b3c6db;
    --line: #394e63;
    --accent: #6de2cb;
    --warning: #ffac86;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0 auto;
  max-width: 70rem;
  padding: 2rem 4%;
  background: var(--bg);
  color: var(--text);
  font: 1rem/1.5 system-ui,sans-serif;
  font-variant-numeric: tabular-nums;
}
h1 { margin: .15em 0; overflow-wrap: anywhere; }
h2 { font-size: 1.2rem; margin: 0 0 .8rem; }
p { margin: .5rem 0; color: var(--hint); }
header small { color: var(--accent); letter-spacing: .15em; font-weight: bold; }
section,article {
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: .65rem;
  padding: 1.25rem;
  margin: 1rem 0;
  break-inside: avoid;
}
.cards {
  display: grid;
  gap: .75rem;
  grid-template-columns: repeat(auto-fit,minmax(10rem,1fr));
  margin-top: 1rem;
}
.cards article { margin: 0; }
article strong { font-size: 1.5rem; display: block; color: var(--accent); }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; }
th,td { text-align: right; white-space: nowrap; padding: .55rem .65rem; }
th { color: var(--hint); font-size: .88rem; }
tr { border-bottom: 1px solid var(--line); }
th:first-child,td:first-child { text-align: left; }
tr:last-child { border-bottom: none; }
svg { display: block; width: 100%; min-height: 7rem; }
.bar { fill: var(--accent); }
.bar:hover { fill: var(--warning); }
.warning { color: var(--warning); }
details { margin-top: 1rem; }
summary { cursor: pointer; color: var(--accent); }
@media print {
  body { background: white; color: black; padding: 0; }
  .scroll { overflow: visible; }
  table { font-size: 9pt; }
}
"""


def safe(value):
    return escape(str(value), quote=True)


def fmt(value):
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.5g}"
    return str(value)


def table(headers, rows):
    columns = "".join(f'<th scope="col">{safe(key)}</th>' for key in headers)
    body = []
    for row in rows:
        cells = "".join(f"<td>{safe(fmt(value))}</td>" for value in row)
        body.append(f"<tr>{cells}</tr>")
    return (
        '<div class="scroll"><table>'
        f"<thead><tr>{columns}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


def section(title, content):
    return f"<section><h2>{safe(title)}</h2>{content}</section>"


def overview(stats):
    cards = [
        ("Samples / second", stats["samples_per_second"]),
        ("Steps", stats["steps"]),
        ("Samples", stats["samples"]),
        ("Total seconds", stats["total_seconds"]),
        ("p95 seconds", stats["p95_seconds"]),
    ]
    return (
        '<div class="cards">'
        + "".join(
            f"<article>{safe(k)}<strong>{safe(fmt(v))}</strong></article>"
            for k, v in cards
        )
        + "</div>"
    )


def chart(windows):
    """Use the same zero baseline for every window, including the tail."""
    peak = max(w["samples_per_second"] for w in windows)
    span = 960 / len(windows)
    bars = []
    for index, w in enumerate(windows):
        rate = w["samples_per_second"]
        height = 150 * rate / peak
        tip = f"Rows {w['first_row']}–{w['last_row']} · {fmt(rate)} samples/s"
        bars.append(
            f'<rect class="bar" x="{index * span}" y="{150 - height}" '
            f'width="{span * 0.9}" height="{height}"><title>{safe(tip)}</title></rect>'
        )
    return (
        '<svg role="img" viewBox="0 0 960 150" aria-label="Throughput by window">'
        + "".join(bars)
        + "</svg>"
        + f"<p>Scale from 0 to {fmt(peak)} samples/s. Windows follow file order.</p>"
    )


def timeline(windows):
    detail = table(
        ["Rows", "Steps", "Samples", "Seconds", "Samples/s", "p95 (s)"],
        (
            (
                f"{w['first_row']}–{w['last_row']}",
                w["steps"],
                w["samples"],
                w["total_seconds"],
                w["samples_per_second"],
                w["p95_seconds"],
            )
            for w in windows
        ),
    )
    return section(
        "Throughput over time",
        chart(windows)
        + "<details><summary>Window values</summary>"
        + detail
        + "</details>",
    )


def phases(groups):
    times = table(
        [
            "Phase",
            "Steps",
            "Samples/s",
            "Median (s)",
            "p95 (s)",
            "p99 (s)",
            "Slowest ID",
        ],
        (
            (
                name,
                s["steps"],
                s["samples_per_second"],
                s["median_seconds"],
                s["p95_seconds"],
                s["p99_seconds"],
                s["slowest_step"],
            )
            for name, s in groups.items()
        ),
    )
    return section("Phase timings", times)


def hardware(groups):
    metrics = {name: g["telemetry"] for name, g in groups.items()}
    if all(
        m["gpu_pct"] is None and m["watts"] is None and m["peak_gib"] is None
        for m in metrics.values()
    ):
        return ""
    data = table(
        [
            "Phase",
            "GPU %",
            "GPU coverage (s)",
            "Watts",
            "Power coverage (s)",
            "Wh",
            "Peak GiB",
        ],
        (
            (
                k,
                m["gpu_pct"],
                m["gpu_pct_seconds"],
                m["watts"],
                m["watts_seconds"],
                m["observed_wh"],
                m["peak_gib"],
            )
            for k, m in metrics.items()
        ),
    )
    return section(
        "Hardware measurements",
        data
        + "<p>Time-weighted means cover measured steps only. Missing readings appear as —.</p>",
    )


def outliers(records):
    if not records:
        return section("Slow steps", "<p>No steps met the threshold.</p>")
    body = table(
        [
            "Phase",
            "Row",
            "Step",
            "Samples",
            "Seconds",
            "Peer median",
            "Ratio",
            "Extra (s)",
        ],
        (
            (
                r["phase"],
                r["row"],
                r["step"],
                r["n"],
                r["seconds"],
                r["peer_median"],
                r["ratio"],
                r["excess_seconds"],
            )
            for r in records
        ),
    )
    return section(
        "Slow steps",
        body
        + "<p>Peers share phase and batch size. Groups need at least three steps.</p>",
    )


def difference(diff):
    comparisons = [("All steps", diff["overall"]), *diff["phases"].items()]
    content = table(
        [
            "Phase",
            "Reference /s",
            "Current /s",
            "Rate change %",
            "p95 change %",
            "Same batch sizes",
        ],
        (
            (
                k,
                r["reference"]["samples_per_second"],
                r["candidate"]["samples_per_second"],
                r["throughput_change_pct"],
                r["p95_change_pct"],
                "Yes" if r["same_batch_sizes"] else "No",
            )
            for k, r in comparisons
        ),
    )
    for key in ["added", "removed"]:
        if diff[key]:
            content += f"<p>Phases {key} · {safe(', '.join(diff[key]))}</p>"
    if not diff["overall"]["same_batch_sizes"]:
        content += '<p class="warning">Batch sizes or step counts differ. Compare like workloads.</p>'
    pairs = diff["paired"]
    content += f"<p>Matched {pairs['matched']} steps. {pairs['slower']} slower, {pairs['faster']} faster, {pairs['unchanged']} unchanged.</p>"
    if pairs["steps"]:
        content += "<details><summary>Matched steps by extra time</summary>"
        content += table(
            [
                "Phase",
                "Step",
                "Samples",
                "Before (s)",
                "After (s)",
                "Change (s)",
                "Speedup",
            ],
            (
                (
                    p["phase"],
                    p["step"],
                    p["n"],
                    p["before"],
                    p["after"],
                    p["change_seconds"],
                    p["speedup"],
                )
                for p in pairs["steps"]
            ),
        )
        content += "</details>"
    if pairs["unmatched"]:
        content += "<details><summary>Excluded step identifiers</summary>"
        content += table(
            ["Phase", "Step", "Reason", "Reference rows", "Current rows"],
            (
                (
                    p["phase"],
                    p["step"],
                    p["reason"],
                    p["reference_rows"],
                    p["candidate_rows"],
                )
                for p in pairs["unmatched"]
            ),
        )
        content += "</details>"
    return section("Comparison with reference", content)


def limits(failures):
    if not failures:
        return ""
    return section(
        "Failed limits",
        table(
            ["Metric", "Observed", "Rule", "Limit"],
            (
                (r["metric"], r["observed"], r["direction"], r["limit"])
                for r in failures
            ),
        ),
    )


def html_report(report, title):
    parts = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">""",
        f"<title>{safe(title)}</title><style>{STYLE}</style></head><body>",
        f"<header><small>TIMEBUG</small><h1>{safe(title)}</h1></header>",
        overview(report["overall"]),
        limits(report.get("failures", [])),
    ]
    if "comparison" in report:
        parts.append(difference(report["comparison"]))
    parts.extend(
        [
            timeline(report["windows"]),
            phases(report["phases"]),
            hardware(report["phases"]),
            outliers(report["slow_steps"]),
            "<footer><p>Elapsed time includes recorded steps only. Percentiles use nearest rank.</p></footer>",
            "</body></html>",
        ]
    )
    return "\n".join(parts)
