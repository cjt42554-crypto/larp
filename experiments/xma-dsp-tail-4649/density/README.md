# #4649 dense convolution experiment

Removing two-partition grouping reduced dense 1024-partition time on CPUs 1, 11, and 29 in both executable targets and both timing windows. CPU 18 behaved differently. Its native Linux medians were about 1.2% faster with the one-partition loop, and its Windows GNU medians under Wine were 5.1–6.3% slower. Changing the ring traversal with one-partition accumulation held fixed had smaller and less consistent effects.

This is a within-PR comparison at shreezzz's `f21a0d60205695cc03ee99715e7e8bba13082cec`. The earlier main-versus-PR test after #2264 established the dense 1024 regression that prompted it. [Review request](https://github.com/larpcity/larp/pull/4649#pullrequestreview-6311827897)

## Dense 1024 partitions

Ratios are paired medians of control time divided by candidate time. Values above one favor the candidate. Grouping compares the original paired kernels with the one-partition kernels while keeping the two descending segments. Traversal compares the two descending segments with per-partition `ring_slot` indexing while keeping one-partition kernels. The short window is 75 timed commands, covering heads 15–89. The full rotation is 1024 timed commands, covering each head once. The `windows` label in the data means short timing windows for **both** executable targets.

| Logical CPU | Executable target | Grouping short | Grouping rotation | Traversal short | Traversal rotation |
| ---: | --- | ---: | ---: | ---: | ---: |
| 18 | Native Linux | 1.011× | 1.012× | 0.998× | 1.002× |
| 18 | Windows GNU under Wine | 0.951× | 0.941× | 1.014× | 1.030× |
| 29 | Native Linux | 1.092× | 1.063× | 1.001× | 1.001× |
| 29 | Windows GNU under Wine | 1.072× | 1.077× | 1.008× | 0.995× |
| 1 | Native Linux | 1.097× | 1.065× | 0.981× | 1.001× |
| 1 | Windows GNU under Wine | 1.060× | 1.067× | 1.000× | 1.015× |
| 11 | Native Linux | 1.074× | 1.051× | 0.990× | 0.993× |
| 11 | Windows GNU under Wine | 1.060× | 1.061× | 0.998× | 0.982× |

The original CPU 29 runs favor single-partition grouping in 39 of 40 dense 1024 pairs. On CPU 18 under Wine, it wins two of ten short pairs and zero of ten full rotations. The additional CPUs 1 and 11 each favor it in all four medians. The neighboring dense sizes give evidence against an effect isolated to an exact count of 1024. On CPU 29 and on both added cores, the short-window grouping median favors single-partition accumulation at 896, 1023, 1024, 1025 and 1152 partitions in both targets.

The observed pair ranges for **all 16** dense 1024 traversal medians include parity. At 1024 partitions with every fourth IR partition zero, grouping medians are 0.988–1.012× and traversal medians are 0.993–1.009×. This sparse control executes the source-identical sparse branch in both arms. Its timing gives a check on run variation and other differences among binaries. [Dense results and pair ranges](review/dense1024.tsv) · [All workloads](review/summary.tsv) · [Individual matched pairs](review/pairs.tsv)

The four logical CPUs are different physical cores on one Ryzen 9 9955HX and one socket. CPUs 1 and 18 share L3 ID 0, and CPUs 11 and 29 share L3 ID 1. The opposite Wine outcomes for CPUs 1 and 18 on the same L3 make an explanation based only on L3 grouping insufficient. Sibling utilization over a batch ranges up to 5.98%. CPU frequency and hardware counters were outside the measurement. These pairs estimate the observed grouping effect within #4649 for each core and executable target. Attributing a share of the earlier main-to-PR delta would require main in the same paired sessions. The traversal comparison applies to one-partition accumulation. Native Windows and a second processor model are outside the sample. [Topology receipt](evidence/topology.tsv)

## Numerical and binary checks

The audit verifies 1,280 timing pairs across eight configurations, with ten pairs per workload and five in each launch order. Every process pair uses the same partition count, exact active count and block count. All recorded medians, ranges and summary percentages agree with independent calculations from the integer nanosecond records. The initial experiment on CPUs 18 and 29 accounts for 640 pairs. The CPU 1 and 11 extension contributes the other 640 pairs with the same binary hashes per target. The summary retains all pairs and reports launch-order and leave-one-pair-out medians.

The measured source was reconstructed from the pinned Git objects and the **normalized tested patches**. The source diff is limited to the dense block in the convolution module. The build environment selected Rust 1.100.1, the pinned main release profile, and `-Clink-arg=-static -Clink-arg=-luuid` for Windows GNU. All 12 launched release and test files match both the Cargo artifact and the SHA-256 recorded at build completion. Results reuse those release/test files within each target. The selected forward and inverse FFT, real packing and unpacking, and gain-ramp text ranges are byte-identical within each target across the three arms. The accumulation routine starts at the same linked address within each target, with code spans of 3,111, 2,044 and 1,799 bytes in Linux and 3,266, 2,168 and 1,912 bytes in Windows GNU, in arm order. Those spans include the sparse branch. The submission routine's text hash varies with the link layout. [Build identities](evidence/builds.json) · [Hot-symbol text evidence](evidence/kernel-layout.tsv)

All three arms pass the focused bitwise check over 103 ring layouts and 210,944 real and imaginary components. The audit finds 64 standalone pass witnesses, with two arm receipts for each of 32 comparison invocations. Each invocation also records 15 DSP tests passed and one ignored per arm, with AVX2 and FMA detected. The sixteen time-domain oracle rows per arm have identical metrics across all configurations, with maximum relative peak error `1.404363054e-6` and RMS error `1.601095854e-6` across 600,064 samples per arm. The bounds are `5e-5` and `2e-5`. [Unit and bitwise witnesses](review/witnesses.tsv)

## Recompute

Use Python 3.9 or later. By default, the audit requires the initial four configurations, then includes complete records for CPUs 1 and 11 individually for each platform. The availability table marks partial and absent runs. Use `--cpus` to require both targets for an explicit CPU set.

```sh
python3 audit.py --out ./all
python3 audit.py --cpus 18 29 --out ./initial
python3 audit.py --runs /path/to/local/experiment --logs /path/to/original/logs --out ./live
```

The included evidence contains the paired timing files, source and binary receipts, numerical results and compact terminal witnesses. To recheck the byte hashes and hot-symbol evidence while the original artifacts are available, use `verify_builds.py RUNS TESTED_KIT FROZEN_HARNESS LOCAL_REPO BUILD_SHA_LOG OUTPUT` with GNU `nm` and `objdump`. This reads the supplied artifacts and local Git objects. The two audit scripts perform no compilation or benchmark execution.
