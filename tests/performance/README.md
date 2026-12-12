# Measure offline performance

[Up: Tests](../README.md)

Run from the checkout. The benchmark generates its inputs in memory and makes
no model requests. Use the short run for exploration.

```bash
.venv/bin/python -m tests.performance
```

## Compare two builds

Use the same machine, interpreter, benchmark code and repeat count. Save each
run outside the source tree. Replace the paths below with unused output paths.

```bash
# Run in the baseline checkout.
.venv/bin/python -m tests.performance --full --repeats 20 > /tmp/fruitfly-before.txt
# Run in the candidate checkout.
.venv/bin/python -m tests.performance --full --repeats 20 > /tmp/fruitfly-after.txt
.venv/bin/python -m tests.performance.compare /tmp/fruitfly-before.txt /tmp/fruitfly-after.txt
```

[Comparison](compare.py) rejects mismatched settings, duplicate or missing cases
and unequal result hashes. Each output row reports the median time ratio and
both allocation peaks. A ratio above one means the candidate was faster.
Raw files also include nearest-rank p95. Each case warms up once.

## Interpret the cases

| Case | Timed work | Result checked |
|---|---|---|
| `estimate` | Estimate a synthetic Provider view | Token count |
| `prepare` | Prepare a request through Core with the shared meter and reducer | Measurement and prepared messages |
| `observations` | Build the index and look up every record | Ordered outcomes and rewards |
| `grouping-defaults` | Normalize installed settings | Effective parameters |
| `compaction-tools` | Check a synthetic history against its budget | Complete decision, including projected messages and state |

The short run uses 198,000 characters in 99 messages. The full run varies length,
message count and pool size. Text includes ASCII, CJK, mixed text and generated
file reports with varying numbers and Unicode symbols.

The separate `peak_bytes` sample measures Python allocations during one operation.
It excludes input fixtures, disk storage, non-Python allocations and model latency.
Recheck correctness independently. These synthetic cases cannot predict whole
application speed or output quality.
