# XMA #2458 paired pacing audit

The 312 runs across both versions delivered all **20,275,200** requested
PCM blocks. Paired median process CPU time rose on balanced input in
each plain-build configuration. The results differed with slot placement.
In the 96-voice even-slot case the head used less CPU on both runtimes.
The paired instrumented decode-to-first-publication P95 rose slightly
on balanced input and fell slightly in the single-parity cases.
[Coverage](evidence/coverage.tsv) ·
[Delivery](evidence/delivery.tsv) · [Resources](evidence/resources.tsv) ·
[Latency](evidence/latency.tsv)

| Balanced input | Plain process CPU median, base → head (ms) | Paired CPU change | Instrumented P95 median, base → head (µs) | Paired P95 difference (µs) |
| --- | ---: | ---: | ---: | ---: |
| Linux, 16 voices | 63.961 → 70.339 | +10.09% | 13.261 → 14.283 | +0.771 |
| Linux, 96 voices | 216.798 → 249.363 | +15.56% | 12.644 → 12.839 | +0.145 |
| Wine, 16 voices | 70 → 90 | +14.29% | 15.950 → 17.150 | +1.250 |
| Wine, 96 voices | 235 → 275 | +14.86% | 15.400 → 15.650 | +0.250 |

Paired changes are medians of the six head-to-base ratios or differences
within an individual round. Each arm's median is a separate statistic.
The plain 96-voice even-slot paired CPU changes were −9.91% on Linux
and −8.71% on Wine. Post-phase resident memory differences across the
plain cells ranged from −0.035 to +0.061 MiB on Linux. The corresponding
Wine working set differences were +0.188 to +0.211 MiB. All comparisons
are within one runtime. The reported lifetime maximum includes startup
and the prefill. One Linux run reported a lower lifetime maximum at the
second endpoint, so the tables retain both readings as observed.
[Resource table and individual pair spreads](evidence/resources.tsv)

## What the records establish

- **Schedule.** Six pairs per case alternate which arm runs first,
  with three base-first and three head-first pairs. The matrix
  source launches a fresh process for each arm, and the archived
  summaries agree with the structured output. The 16-voice workload
  uses 400 ticks and 12 PCM blocks of ring capacity per voice. The
  96-voice workload uses 300 ticks and four ring blocks. Both request
  four blocks per voice per tick at the nominal 10.667 ms period.
  Plain runs also include the 16-voice idle case. The captured
  settings record unlocked audio pages and priority request 1.
  [Trial records](evidence/trials.tsv)
- **Worker activity.** The probe measures the process thread-count
  increase after prefill and checks that it stays stable through the
  phase. All base runs report one decoder worker and all head runs
  report two. The latency hook identifies the executing worker by
  thread name and validates ring ownership before recording each
  sample. The 2,526,345 raw frame records verify worker 0 at base,
  both workers for balanced head, worker 0 for even-slot head, and
  worker 1 for odd-slot head. Each worker's recorded intervals are
  serial. The two balanced-head workers have overlapping recorded
  intervals. The timestamps describe decode-to-publication windows,
  which can contain time spent off CPU. [Worker and latency totals](evidence/latency.tsv)
- **Clock increments.** Across these observations, Wine process CPU
  time is recorded in multiples of 10 ms. Two Wine idle observations
  are zero and the paired idle CPU ratio is left undefined. Wine
  frame start and duration values are multiples of 100 ns. Linux
  values have a measured greatest common divisor of 1 ns for process
  CPU time and frame start and duration. These are observed increments.
  Clock accuracy and the cost of each observation remain outside this
  check. [Clock receipt](evidence/clocks.tsv)
- **Builds.** The eight staged binaries match their SHA-256 receipts,
  and the synthetic fixture and probe source hashes match the build
  records. The logs name base `0605797f0bc087caba53f2f2488270c45a0731d1`
  and head `3535caa608a11ef59cd2a14df3d3b118c0566f84`. This checks the
  files staged for the matrix. Per-process binary hash attestation
  was outside the archived output format. [Build commitments](evidence/build-sha256.tsv)

CPU measures the process over the timed phase, including the consumer
and the workers. Resource conclusions above use plain builds. Latency
uses the instrumented builds and nearest-rank P50 and P95 per trial.
The frame measurement starts immediately before decode and ends after
the first block's publication. Waiting for a decoder to begin, the
rest of the PCM blocks, output mixing, and title-level audio outcomes
remain open.

## Replay the audit

The first command reads the eight archived matrices, the public probe
kit and the matching build receipts. The second command starts with
the exported trial summaries and verifies the supplied aggregate tables
and percentile-rank witnesses. It can also read a directory containing
the eight original `summary.tsv` files. Raw frame and binary SHA
verification require the corresponding original inputs.

```bash
python3 -B audit.py raw PATH_TO_XMA_PACING --out RAW_AUDIT_OUTPUT
python3 -B audit.py summaries evidence --out SUMMARY_AUDIT_OUTPUT
```

The audit uses the Python 3.11+ standard library. Results contain the
derived tables and public digests. The raw phase output and binaries
stay with the original captures.
