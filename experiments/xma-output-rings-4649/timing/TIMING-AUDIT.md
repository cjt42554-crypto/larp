# Independent XMA timing audit

The buffered bit reader lowers per-frame CPU time on all 28 audible
scenario, ring and CPU-affinity combinations. Preserving #2818's PCM
rounding on the #4649 branch adds a small CPU cost and restores PCM
parity in the recorded cases. The comparison uses production
`Xma::pump` with synthetic audio on one Ryzen 9 9955HX.
[Paired results](evidence/effect-summary.tsv) · [PCM counts](evidence/pcm-summary.tsv)

| Comparison | CPU 11 median, % | CPU 29 median, % | Range across both affinities, % |
| --- | ---: | ---: | ---: |
| Main to #2818 | −31.07 | −31.12 | −32.91 to −17.66 |
| #2818 to #2818 plus buffered reader | −7.25 | −7.13 | −8.28 to −4.80 |
| #4649 to #4649 with the PCM correction | +1.80 | +1.79 | +0.43 to +2.21 |
| Buffered #2818 to #4649 with the PCM correction | −18.31 | −18.34 | −20.44 to −8.15 |
| Main to #4649 with the PCM correction | −47.66 | −47.73 | −50.74 to −28.06 |

Each affinity value is the median of 14 equally weighted audible
configuration medians. Each configuration median uses 20 paired
processes per arm. The uncorrected wall-time-per-frame statistics
agree in direction across all audible configurations for these
comparisons. Every audible configuration for the PCM correction
has a positive median and first quartile for corrected CPU time.
The full #4649 comparison combines several implementation changes.
Use the buffered-only comparison to attribute the effect of the
reader. All cases exercise the XMA decode pipeline.

## Design and data checks

- The original runner executed 1,800 timed processes per affinity
  across 18 configurations and five arms. The audit checks actual row
  order, 20 complete blocks, each arm in each position four times per
  configuration, and ten precedences in each direction for every pair.
  The 18 configuration positions rotate. Identical frame, block and
  pass counts follow from the fixtures in every arm.
- Each process discards one warm-up playback and measures six. The
  totals cover 62,655,600 synchronous pump calls. Packet reading, XMA
  decoding and ring publication are inside the measured pass.
  Fixture setup, ring consumption and wake-up latency are outside it.
  The recorded p95 is an order statistic of passes within a process,
  followed by a median of paired p95 ratios across processes.
- The audit rederives every published statistic from the process
  records, including inclusive quartiles, order-specific medians and
  the direction count. All 864 statistic rows match. Per-pass traces
  are unavailable, so the audit checks the stored percentile bounds
  and arithmetic. Four corrupt-record controls failed as expected.
  [Input identities](evidence/inputs.tsv) · [Negative controls](evidence/mutation-checks.tsv)
- The 230 PCM receipt rows match across affinities. Each arm covers
  29,824,000 PCM words across two ring sizes per affinity. Main,
  #2818, the buffered arm and the corrected #4649 have matching
  hashes. The original #4649 reports 20 one-LSB differences per
  affinity, one in each affected voice and ring receipt. Repeated
  voices and alternate ring shapes cover repeated input. The raw
  PCM was temporary. The audit checks receipt consistency and
  independently hashes the expected literal zero stream for the
  silent controls.

## Sensitivity and scope

CPU time wraps the inner wall-clock readings. The analysis subtracts
each process's median empty-probe CPU cost per pump call. The reported
median control costs range from 130 to 180 ns. The subtraction accounts
for a median 2.2% of raw measured CPU, reaching 42.3% in one process.
Repeating the paired arithmetic with raw CPU time gives the same
direction for all 216 CPU-frame cells. The biggest change is 9.642
percentage points on a silent mono case. Report silent throughput
with the raw or wall result alongside the corrected result.

The two affinities' CPU-frame medians differ by a median 0.099
percentage points and at most 0.521. The only direction switch is a
silent mono comparison at 31 ring blocks, between +0.048% and −0.127%.
Within one affinity, the largest AB versus BA CPU-frame gap is 1.321
percentage points. The typical absolute first-cycle versus
second-cycle gap is 0.143 percentage points for CPU-frame medians.
One wall-p95 cell shifts by 11.2 points across cycles. Small tail
effects therefore need another controlled repeat. CPU 29 ran before
CPU 11 on the same host. A cross-platform or CPU-family claim needs
an additional host. A scheduling claim needs the asynchronous worker
and an explicit consumer cadence. [Sensitivity](evidence/sensitivity.tsv)
· [Clock control](evidence/clock-control.tsv)

## Build provenance and replay

The timing launcher selected the retained original build. All five
executables match the hashes recorded at build time before either run.
Those hashes appear in the measured column of
[build-identity.tsv](evidence/build-identity.tsv). The later rebuild
used matching XMA source, coefficient tables, audio harness source,
Cargo lockfile and fixture bytes. All five rebuilt ELF digests and
executable text section digests differ from the measured digests. Use
the measured column to identify the timing inputs. The benchmark
source and input receipts can be verified independently of the
retained binaries.

With this report and auditor alongside the benchmark sources and the
`core-11` and `core-29` data, run the following command. It performs
the audit without rebuilding or timing the benchmark.

```sh
python3 -B audit_xma_timing.py . --out checked
```

When the original and rebuilt binaries are also available, the
optional `audit_build_identity.py` compares their inputs and ELF
identities. It uses `readelf` to locate the executable text section.
Use `--build-receipt` with [the measured receipt](evidence/measured-executables.sha256)
to bind the retained binaries to the original recorded hashes.
