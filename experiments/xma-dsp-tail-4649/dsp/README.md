# #4649 convolution replication after #2264

Across two physical cores of one Ryzen 9 9955HX, #4649 was faster in every paired run for dense IRs of 1–64 partitions and for the three IRs with about 25% zero partitions. Dense 257-partition runs were close to parity. Dense 1024-partition medians were 1.5–4.5% slower, while dense 6000-partition medians were 4.0–6.1% faster. These comparisons cover native Linux and Windows GNU executables under Wine on the same Linux host. [Paired timing calculations](review/timing.tsv) · [PR review request](https://github.com/larpcity/larp/pull/4649#pullrequestreview-6311827897)

## Scope and attribution

The control is main `6bf24d1fb2da9621ddd9af4710727e5f2d2781ae`, with Kisanae's #2264 AVX2+FMA complex multiply and multiply-accumulate. The candidate is shreezzz's DSP implementation at `f21a0d60205695cc03ee99715e7e8bba13082cec`. The candidate adds AVX2+FMA FFT and gain handling, paired partition accumulation, contiguous dense ring traversal, and exact-zero partition skipping. The standalone harness calls the actual archived DSP activation and submission functions for both builds. The omitted old `main_ref` benchmark uses a full complex FFT reference. [#2264](https://github.com/larpcity/larp/pull/2264) · [#4649](https://github.com/larpcity/larp/pull/4649)

Rust/Cargo 1.100.1 compiled each target with the same release profile, thin LTO and line tables. The archived production-source hashes and the five common harness hashes match across the replication and pilot. Within each target in the replication, test and timing receipts identify the same build for both core assignments. Source hashes also match eight blobs read from the pinned Git objects.

## Formal replication

| IR partitions | Active | Linux CPU 11 | Linux CPU 29 | Windows GNU / Wine CPU 11 | Windows GNU / Wine CPU 29 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 2.303× | 2.324× | 2.419× | 2.428× |
| 8 | 8 | 2.055× | 2.058× | 2.044× | 2.057× |
| 32 | 32 | 1.533× | 1.526× | 1.586× | 1.580× |
| 64 | 64 | 1.269× | 1.254× | 1.351× | 1.347× |
| 257 | 257 | 0.994× | 0.995× | 1.013× | 1.008× |
| 257 | 192 | 1.280× | 1.280× | 1.340× | 1.333× |
| 1024 | 1024 | 0.957× | 0.963× | 0.985× | 0.981× |
| 1024 | 768 | 1.305× | 1.241× | 1.332× | 1.242× |
| 6000 | 6000 | 1.041× | 1.065× | 1.062× | 1.056× |
| 6000 | 4500 | 1.358× | 1.356× | 1.446× | 1.364× |

Each cell is the median of ten adjacent main-time / PR-time ratios. A ratio greater than one favors the PR. The audit verifies both process positions, alternating first arm, block count, active count, and reported rounded summary for each pair. Each cell has five pairs in each launch order, giving 400 pairs and 800 timed processes across the formal run. [All recomputed pairs](review/pairs.tsv) · [Formal run receipts](evidence/replication/)

- All 160 dense 1–64 pairs and all 120 sparse pairs favor the PR. Sparse IRs drop delays 0, 4, 8 and onward, leaving 192 of 257 partitions or 75% active at larger sizes.
- For dense 257 partitions, the two Linux medians were 0.994–0.995× and the two Wine medians were 1.008–1.013×. For dense 1024 partitions, 32 of 40 pairs favored main. Each of the four 1024-partition ranges still crosses parity.
- For dense 6000 partitions, 37 of 40 pairs favor the PR. One or more pairs favored main in three of the four configurations. The small median gain is a result for this particular long IR and host.

The terminal topology maps logical CPU 11 to physical core 11 with sibling 27, and logical CPU 29 to physical core 13 with sibling 13. Both cores are on socket 0 and share the same L3 cache. Linux reported 0.06–0.95% busy on those SMT siblings during the runs. The Windows GNU processes used the Wine launcher from GE-Proton11-16. This replicates across cores and executable targets on one machine. Native Windows and different CPU models remain unmeasured. [Topology](evidence/topology.tsv) · [Run sizes and sibling activity](review/runs.tsv)

## Anomalies and sensitivity

The primary medians include all 400 formal pairs. The audit marks observations outside the 1.5-IQR fences on log pair ratios, using inclusive quartiles within a single cell. It applies the same descriptive rule to each arm's times, which can flag an arm without flagging the pair ratio. Of 400 pairs, 30 have a ratio flag and 62 have at least one flag. These are diagnostics for ten-pair cells.

For example, round 10 on Linux CPU 11 at 1024 partitions with 768 active gives 1.702× when main takes 16.83 ms for 75 blocks and the PR takes 9.89 ms. Its all-pair median is 1.305× and the ratio-flag sensitivity median is 1.299×. Wine CPU 11 at 6000 partitions with 4500 active has the largest absolute range among the four long sparse configurations, 1.186–1.603×, with a median of 1.446×. Its median is the same upon setting the two ratio-flagged pairs aside in the sensitivity calculation.

Across the 40 formal cells, the largest absolute change in the sensitivity median is 0.009×, and all medians stay on the same side of parity. The derived table also reports medians by launch order and leave-one-pair-out ranges. The two launch-order medians for the dense 1024-partition Wine CPU 11 cell straddle parity. Treat that cell's 1.5% median slowdown with that variation in view. [Flagged pairs](review/outliers.tsv) · [Sensitivity and launch order](review/timing.tsv)

## Numerical checks and exclusions

The formal check ran on CPU 11 for each target, with AVX2 and FMA reported. Each main/PR binary passed 14 upstream DSP unit tests and all 16 standalone checks over 600,064 samples. The numerical files are byte-identical between the Linux and Wine runs and the pilot. These files record aggregate waveform errors.

| Variant | Maximum relative peak | Maximum relative RMS |
| --- | ---: | ---: |
| Main | 1.367e-6 | 1.578e-6 |
| #4649 | 1.404e-6 | 1.601e-6 |

The independent `f64` time-domain reference asserts the PR's limits of `5e-5` relative peak and `2e-5` relative RMS by case. The stimuli include impulses, alternating samples, pseudorandom samples, non-finite input where the reference has zeros, gain ramps, ring wrap, and silent IR and output. The production exports publish the expected command status and ticket. The extra output sample serves as a write guard. The XMA decode fixture is compiled out in the standalone build, the original ignored microbenchmark remains ignored, and the PCM rounding study is outside this DSP audit. [Numerical receipt check](review/numerics.tsv) · [Original correctness results](evidence/correctness/)

The timed region starts after activation, IR allocation, periodic history seeding and 16 warmup commands. It measures the actual mono 1024-sample submissions with finite synthetic data including input scrubbing, transforms, accumulation, gain, and completion. Process startup, IR construction cost, in-title audio performance, and the scalar fallback are outside the timing comparison.

## Pilot

The earlier native Linux pilot used logical CPU 18, physical core 2 on the same socket and in the other L3 cache group, with seven pairs per workload. Its 70 pairs stay separate from the formal 400. The large gains on short dense and sparse IRs repeated. The pilot's dense 257-partition median of 1.045× has a 0.941–1.112× range, and the formal medians are nearer parity. The pilot's dense 1024-partition median was 0.995× with a 0.966–1.029× range. [Pilot receipt and samples](evidence/pilot/) · [Pilot rows in the audit](review/timing.tsv)

## Reproducing the audit

Use Python 3.9 or newer. The summary reads the included receipts and produces the four derived timing tables and the numerical table. It requires no build, network access, Wine launch or game data.

```sh
python3 summarize.py --out ./recomputed
python3 summarize.py --out ./recomputed --repo /path/to/local/larp
```

The second form also verifies the pinned production blobs against an existing Git object store. To reproduce the workload itself, run `harness/build.py` against a local repository with both pins and an existing Rust 1.100.1 toolchain. The builder uses `--offline`. For Windows GNU, use `--target x86_64-pc-windows-gnu` with an existing GNU linker and target. The same `harness/run.py` takes `--mode check` or `--mode bench --rounds 10`. Use `--cpu` on Linux for single-CPU affinity. For a Windows GNU binary under an existing Wine launcher, provide `--suffix .exe --launcher /path/to/wine`. Use the same chosen core for both arms of each pair.

With an existing Rust 1.100.1 installation active, run the following from this directory. Adjust the CPU number to an allowed CPU on the test system.

```bash
python3 -B harness/build.py /path/to/larp ./bin
python3 -B harness/run.py ./bin ./checked --mode check --cpu 11
python3 -B harness/run.py ./bin ./linux-11 --mode bench --rounds 10 --cpu 11
```

For the Windows GNU runs, add `--target x86_64-pc-windows-gnu` when building and `--suffix .exe --launcher /path/to/wine` to each runner invocation. Use a separate output folder for each build and run. The [integration checks](../integration/README.md) include the XMA-driven test separately.
