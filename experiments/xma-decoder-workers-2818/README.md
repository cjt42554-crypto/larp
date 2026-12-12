# XMA refill latency with one or two workers and stock or AVX2 decoding

**The two-worker change lowered first- and last-block P95 in all 12 paired blocks of every balanced workload, with either decoder, in both acquisitions.** With two workers, the AVX2 change also lowered last-block P95 in every block. The single-worker AVX2 effect depended on load and acquisition. The combined CPU result also changed direction in some cells.

These comparisons use synthetic mono XMA input, paced consumers and the production voice-worker code. They stop at APU ring publication. They cannot determine audible delay, actual game dropouts or the cost of other game work. [Full comparison with direction counts, order and interactions](contrast/replication.md) · [Definitions](contrast/README.md)

## Four builds per paired block

| Arm | Source | Workers | Decoder |
| --- | --- | ---: | --- |
| A | [35746f06](https://github.com/larpcity/larp/commit/35746f06691f80007b0e9f7753aaadeacc196983) | 1 | Stock |
| B | [#2458](https://github.com/larpcity/larp/pull/2458) `5857cebf` | 2 | Stock |
| C | [#2818](https://github.com/larpcity/larp/pull/2818) `3c34ea67` | 1 | AVX2 |
| D | Trial merge tree `f4fa1c29` | 2 | AVX2 |

[build_four.py](build_four.py) checks the merge tree and the file changes in the measured components. [factor.py](factor.py) specifies the complete order. Within each runtime, load and observer combination, the sequence cycles through ABDC, BCAD, CDBA and DACB. Each arm occurs three times per position in the 12 blocks. Runtime and load are interleaved. The second acquisition repeats the design from another build of all 16 binaries.

| Runtime and voices | Last-block P95, D vs A, first series | Second series | Pairs lower in each |
| --- | ---: | ---: | ---: |
| Linux 16 | −52.35% | −53.51% | 12/12 |
| Linux 96 | −37.66% | −39.03% | 12/12 |
| Wine 16 | −57.78% | −58.77% | 12/12 |
| Wine 96 | −38.92% | −38.91% | 12/12 |

Percentages are medians of paired changes within each block. On Linux at 96 voices, **C vs A** went from +2.6% (5 lower, 7 higher) to −7.8% (10 lower, 2 higher) on the same endpoint. On Wine at 96 voices the D vs A paired CPU median went from +5 ms to −15 ms. CPU includes the consumer and workers. Wine process CPU readings had 10 ms granularity. Separate process pairs supply the plain resource and instrumented latency measurements.

- [First 384 runs](four/factor.tsv), [schedule and effects](four/analysis/contrasts.tsv), [executable and raw-record digests](four/factor-inputs.tsv)
- [Rebuilt 384 runs](repeat/factor.tsv), [schedule and effects](repeat/analysis/contrasts.tsv), [executable and raw-record digests](repeat/factor-inputs.tsv)

## What was measured

Each balanced run used 16 voices with a 12-block ring for 400 ticks, or 96 voices with a four-block ring for 300 ticks. The consumer requested four blocks per tick at 48 kHz, nominally 10.667 ms. Both 384-process series delivered all **27,033,600 requested blocks each**, including the plain and observed processes. The refill runs in each series account for 13,516,800 of those blocks. The [observer](refill/refill.rs) pairs an accepted vacancy with its first and last publication in that ring after removing prefill. Tail publications are retained. Host scheduling can move these measurements. The timing code itself also has a cost.

A separate [dispatch check](results/dispatch.tsv) used 64 new processes with counters enabled. It recorded 26,880 AVX2 overlap calls and 26,880 AVX2 mono PCM calls. The forced scalar and idle controls had zero such calls. Stereo dispatches were zero throughout. This proves the selected kernels ran in the counted fixture. The timing builds contain no dispatch counters.

### Separate checks with the AVX2 decoder held fixed

These use C and D only. They include parity-skewed slot populations and deliberately small buffers, which are outside the balanced factorial comparison.

- [312 plain and decode-observer runs](results/check-basic/coverage.tsv) and [260 refill-observer runs](results/check-refill/coverage.tsv) were paired by configuration. [Release and publication checks](results/check-raw.tsv) include final tail counts.
- In [144 one-block plain runs](results/check-single/delivery.tsv) the consumer requested 921,600 blocks. Two Wine single-worker runs each missed 16, one with even slots in round 6 and one with odd slots in round 9. Their largest recorded dispatch delays were 3.8545 and 3.435334 ms versus a 2.667 ms period. [Two affected rows](results/check-single/shortfalls-and-late.tsv). This association alone cannot establish a cause. This configuration differs from the four-block series.
- The test setup also includes 48 smoke observations with an intentional starvation control. These do not contribute to the four-build results.

## Recheck without a device

Use Python 3.12+ and GNU coreutils from the bundle directory. The first verifier checks the two-arm tables. The second rebuilds the four-arm comparisons for both series, checks the executable references, validates source overlay hashes and checks dispatch counts. The nine tests cover the contrast calculator. The archive contains source, synthetic inputs, numerical summaries and digests. Large raw event streams were replayed locally using `--recheck` and are omitted here. The archived summary alone cannot recreate each event time.

```bash
set -euo pipefail
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
python3 -B verify_four.py
(cd contrast && python3 -B -m unittest test_analyze)
```

## Fresh acquisition

The host used a Ryzen 9 9955HX on Linux, Rust 1.100.1, native x86-64 and Windows GNU under GE-Proton11-16 in Xvfb. The probe ran with affinity to logical CPUs 4–7. The recording requested `LARP_AUDIO_LOCK=0` and `LARP_XMA_PRIORITY=1`. These are requested parameters. No native Windows scheduling measurement is implied. Use a fresh absolute `out`, a local Git clone `repo` with the three pins, an offline Cargo cache, Xvfb, POSIX MinGW tools, a Wine executable and initialized disposable prefix in `WINE` and `WINEPREFIX`. The compiler needs the Windows GNU target.

```bash
set -euo pipefail
mkdir "$out"
export RUSTUP_TOOLCHAIN=1.100.1 CARGO_INCREMENTAL=0 CARGO_NET_OFFLINE=true
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
python3 -B build_four.py "$repo"
for trial in first second
do
    build="$out/build-$trial"
    data="$out/data-$trial"
    python3 -B build_four.py "$repo" "$build"
    taskset -c 4-7 xvfb-run -a python3 -B factor.py "$build/stock" "$build/simd" "$data"
    xvfb-run -a python3 -B factor.py "$build/stock" "$build/simd" "$data" --recheck
    python3 -B contrast/analyze.py "$data/factor.tsv" --out "$data/analysis"
done
```

For the separate two-arm and dispatch checks, keep the same environment. The scripts use the synthetic packet in [kit](kit/active-mono.hex), without a game installation.

```bash
d="$out/two-arm"
bash run-probes.sh "$repo" "$d" linux
bash run-probes.sh "$repo" "$d" wine
python3 -B audit/audit.py raw "$d" --out "$d/check-basic"
python3 -B refill-audit/audit.py "$d" --out "$d/check-refill"
python3 -B refill-audit/raw_audit.py "$d" "$d/check-raw.tsv"
python3 -B single/check.py "$d" "$d/check-single" --raw
python3 -B capture.py "$d" "$out/summary"
python3 -B verify.py "$out/summary"
python3 -B dispatch.py "$repo" "$d/count-linux"
python3 -B dispatch.py "$repo" "$d/count-wine" --target x86_64-pc-windows-gnu
bash dispatch.sh "$d"
python3 -B dispatch_audit.py "$d/dispatch" "$out/dispatch.tsv"
```

Fresh runs can have different delivery counts, costs and latency distributions. The frozen-results checkers report the original observations. Keep the raw events for an independent audit. AI-assisted. Cache: NONE.
