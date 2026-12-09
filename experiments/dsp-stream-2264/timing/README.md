# Partitioned mono reverb timing for Larp #2264

PR `e902f10e` shortened the CPU time for a continuous stream with 13 or 64 impulse-response partitions on the AMD Ryzen 9 9955HX. The comparison used the exact parent `13e71fe8` and PR head `e902f10e`, built in release mode with Rust 1.99.1 and the default x86-64 code generation. Both workers reported AVX2 and FMA available. [Pull request](https://github.com/larpcity/larp/pull/2264) · [Exact parent](https://github.com/larpcity/larp/commit/13e71fe84009bd3fe9a8832f9b9776dd4b3195c4) · [Exact PR head](https://github.com/larpcity/larp/commit/e902f10e05d751ccb3b4eb511627593b0133a6d7)

| IR partitions | Logical CPU 14, parent → PR | Paired change, P10 to P90 | Logical CPU 11, parent → PR | Paired change, P10 to P90 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 6.096 → 5.384 µs/block | −8.87%, −20.18% to +0.96% | 7.092 → 6.201 µs/block | −8.67%, −22.92% to +3.11% |
| 13 | 9.947 → 7.825 µs/block | −19.32%, −29.88% to −9.39% | 10.993 → 8.342 µs/block | −23.12%, −32.92% to −11.38% |
| 64 | 21.576 → 14.807 µs/block | −28.60%, −37.20% to −18.49% | 24.440 → 16.904 µs/block | −30.10%, −37.54% to −16.15% |

Absolute figures are medians for each executable. The change is the median of the per-pair percentage differences. P10 to P90 gives the empirical spread. Each run also paired two copies of the parent in 32 batches per partition count. Their paired medians ranged from −3.34% to +3.30%. All parent-versus-parent spreads crossed zero. The 1-partition spread crossed zero with the PR on both cores. The workload measures warmed single-stream processing on Linux. [All paired statistics and wall-time controls](results/summary.tsv)

## Workload and verification

The fixture calls `XDspConnectWithMaximumStreamLimit`, `XDspActivate`, and `XDspSubmitCommand` with an ordinary mono 1,024-frame stream. The workers reuse the allocated streams across batches. One cycle contains 64 consecutive blocks of seeded, finite PCM. Each input word is an exact multiple of 1/32768, with magnitudes below or equal to 0.5. Sparse impulse responses use ten taps per partition with equal-gain adjacent pairs, so their omitted Nyquist bin is exactly zero. Inputs use five gain ramps. Every timed block goes through the same submit entry point as the runtime.

Each worker fills the partition ring with one complete cycle, then runs four unreported warm-up batches. A batch measures eight timer intervals of 64 blocks each. Each interval uses the calling thread's `CLOCK_THREAD_CPUTIME_ID` plus a monotonic wall timer. There are 64 alternating AB/BA pairs per partition count, with both resident workers pinned to the same logical CPU and one worker active at a time. Logical CPUs 14 and 11 correspond to distinct physical cores. Host CPU frequency scaling remained on `powersave`. [Primary run settings](results/primary/settings.tsv) · [Repeat settings](results/repeat/settings.tsv)

Every output period is verified outside the timer. The worker fills the buffer with NaNs before each period. The fixture rejects unwritten or nonfinite outputs, verifies all returned tickets and status counters, and compares every sample to a double-precision, direct time-domain convolution using the same block delay, gain ramp, synthesis gain of 2 and second-half output window. The worst observed absolute error over both runs was **1.565 × 10⁻⁷**. The input PCM, gain and IR digests agree across versions, and each version's PCM digest is stable. The two copies of the parent also agree bit for bit. The raw tables cover 576 measured pairs with 512 blocks per executable in each pair. [Primary pairs](results/primary/pairs.tsv) · [Repeat pairs](results/repeat/pairs.tsv)

## Reproduce

Use Linux x86-64 with AVX2 and FMA, Git, `taskset`, Python 3.12 or newer, and the pinned Rust toolchain on `PATH`. The Git clone needs the exact commits listed above. The build script prepares independent source and target directories, using the repository's portable `tools/audio-tests` crate. It changes only test registration and the portable import of the production DSP module. It checks the archived DSP source, FFT and convolution against the pinned Git trees before that registration.

```sh
python3 -B build.py /path/to/larp /path/to/new-build-directory
python3 -B measure.py /path/to/new-build-directory /path/to/new-results-directory --cpu 14
python3 -B summarize.py /path/to/new-results-directory
```

To check the included source and recalculate the table without running audio processing:

```sh
sha256sum -c SHA256SUMS
python3 -B summarize.py results/primary results/repeat | diff -u results/summary.tsv -
```

`a_*` fields represent the exact parent. `b_*` fields represent the PR head for `AB` and a second copy of the parent for `AA`. Digests use FNV-1a over each period's little-endian float32 bytes. The archived test worker uses the same input and response generators for both source trees.
