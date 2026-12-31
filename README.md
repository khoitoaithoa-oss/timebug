# timebug

Find the slowest step in a batch job and measure throughput from a JSON log.
The command uses only the Python 3 standard library.

Save this example as `steps.json` and run `python timebug.py steps.json`.

```json
{
  "steps": [
    {"step": 62, "n": 16, "seconds": 2},
    {"step": 63, "n": 8, "seconds": 0.5}
  ]
}
```

The example processes 24 samples in 2.5 seconds, or 9.6 samples per second.
Step 62 takes the longest. Throughput uses total samples divided by summed
step time, so a smaller final batch counts correctly. Time between steps
is excluded.

The input can also be a non-empty array of step objects. Each row needs a
positive integer `n` and a finite positive duration in `seconds`. The optional
`step` identifier defaults to the one-based row number. The JSON summary
reports the first slowest step in a tie and uses nearest rank for p95.

Run the tests with `python -m unittest -v`.
