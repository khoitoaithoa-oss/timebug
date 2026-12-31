# timebug

Measure batch jobs, find slow steps, and compare two runs from the command line.
Use Python 3.10 or newer. The CLI and recorder use only the standard library.

## Try a comparison

Run these commands from the repository root.

```sh
python timebug.py examples/after.jsonl
python timebug.py examples/after.jsonl --compare examples/before.csv --format html --window 2 -o report.html
```

Open `report.html` in a browser. It contains the chart, comparison tables and
step details in one file. It loads no remote resources and needs no JavaScript.

The example logs are synthetic. Both contain 168 samples in eight steps.
The second run finishes in 4.8 seconds, averaging 35 samples per second.
Its training phase is faster, but evaluation step 2 takes 1.4 seconds, up
from 0.8. Expand the matched steps to see where time was gained or lost.

## Input

Choose a JSON array, a JSON object with a `steps` array, JSON Lines, or CSV
with a header. The CLI infers the format from the extension. Use
`--input-format jsonl` to override it. An extensionless file defaults to JSON.

```json
{
  "steps": [
    {"step": 62, "n": 16, "seconds": 2},
    {"step": 63, "n": 8, "seconds": 0.5}
  ]
}
```

| Field | Meaning |
| --- | --- |
| n | Positive integer sample count |
| seconds | Positive finite duration. Use milliseconds instead if measured in ms |
| step | Optional identifier, defaults to the one-based row number |
| phase | Optional group label, defaults to default |
| gpu_pct | Optional average GPU utilization from 0 to 100 |
| watts | Optional average power for this step |
| peak_gib | Optional peak memory in GiB |

The reader also understands `global_step`, `task_id` and
`peak_allocated_GiB` as aliases for step, phase and peak_gib.
Unknown fields are ignored. Blank CSV cells omit optional fields.
Use UTF-8. Blank lines in JSON Lines do not count toward step numbers.

## Record a job

```python
from tbcore.recorder import Recorder

with Recorder.create("timings.jsonl") as timer:
    for i in range(5):
        with timer.measure(phase="compute", step=i, n=10000):
            total = sum(x * x for x in range(10000))
```

The recorder writes one line per successful block. A failed block propagates
its exception and writes no timing. For asynchronous devices, supply a
synchronization callback, for example `synchronize=torch.cuda.synchronize`
in a PyTorch application. The callback runs before both timestamps. Explicit
synchronization can affect throughput if a workload normally overlaps steps.

To measure an iterable with a smaller last batch, consume the generator.

```python
from tbcore.recorder import Recorder

with Recorder.create("batches.jsonl") as timer:
    for result in timer.batch_map(sum, range(250001), batch_size=10000):
        print(result)
```

Batch assembly and consumer work are excluded. Use an eager function that
finishes the work before returning. The recorder is intended for a single
writer. Use separate logs for concurrent workers.

To import an external measurement, call
`timer.record(0.25, n=8, phase="eval")`. For operations measured with
`with timer.measure(n=8) as readings:`, assign optional readings to
`readings.gpu_pct`, `readings.watts` and `readings.peak_gib` inside the block.
The recorder does not poll the hardware.

## Select steps and export results

```sh
python timebug.py examples/after.jsonl --phase train --skip 1 --details
python timebug.py examples/after.jsonl --format csv -o phases.csv
python timebug.py examples/after.jsonl --window 2 --slow-factor 2 --details
```

Use `-` for standard input. For example, in PowerShell run
`Get-Content examples/after.jsonl | python timebug.py - --input-format jsonl`.

- Repeat `--phase` to include more than one group.
- `--skip` and `--limit` apply once to the selected sequence in file order.
- Comparisons apply the same filters independently to each log.
- JSON defaults to a compact summary. Comparisons and limits enable details.
- CSV contains a total row and one row per phase. It supports a single run.
  Spreadsheet formula prefixes in phase labels are escaped with an apostrophe.
- Output goes to stdout unless you use `-o`. Choose a new filename each time.
  The CLI and recorder refuse to replace existing files.

## Interpret the numbers

Throughput divides total samples by summed duration. For the two-step JSON
example, 24 samples in 2.5 seconds give 9.6 samples per second. This excludes
idle gaps. Overlapping steps can make the sum exceed wall time.

Percentiles use nearest rank. The median averages the two middle values for
an even sample count. Standard deviation describes the population of recorded
steps. The first occurrence wins a tie for longest duration.

Windows are consecutive groups of steps. A final short window is retained.
Slow-step detection compares a step with the median of its phase and batch
size, including the step itself. At least three peers are required. The default
threshold is twice the median. Extra time is duration minus the peer median.

GPU utilization and power are weighted by measured duration. Each metric
includes its own coverage in seconds. Energy in Wh integrates only available
power measurements. Missing values do not imply zero consumption.

## Compare like workloads

`--compare` takes the earlier log. The positional file is the current run.
A positive throughput change indicates higher throughput. A positive p95
change indicates higher latency.

The overall comparison includes all selected steps. The paired section only
compares unique phase and step combinations with equal sample counts. CSV
identifier 1 matches JSON integer 1. Identifier 001 stays distinct.
Use explicit step IDs when order can change. If IDs are missing, pairing
relies on row position. Matching IDs alone cannot establish identical work.

Paired speedup divides earlier duration by current duration. Aggregate speedup
uses the ratio of the two totals across matched steps. Median speedup gives
each matched step the same weight.

## Check a performance budget

```sh
python timebug.py examples/after.jsonl --phase train --skip 1 --min-rate 45 --max-p95 0.5
```

Limits include equality. A memory limit requires at least one peak reading.
Use `--max-memory` with a value in GiB. Checks apply to the current selection.

| Exit | Meaning |
| --- | --- |
| 0 | Analysis succeeded and all requested checks passed |
| 1 | A limit failed. The report is still available |
| 2 | Invalid input, invalid arguments or a file error |

## Development

Run `python -B -m unittest -v` from the repository root.
The tests include subprocess checks for the examples and use temporary files.
No GPU or network connection is required.
