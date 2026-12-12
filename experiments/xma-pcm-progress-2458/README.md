# XMA worker progress and decoder integration

[The small test commit](https://github.com/cjt42554-crypto/larp/commit/4698472b44fa3993a2390f8f6d39989e83e338d1) applies to [#2458 at 5857cebf](https://github.com/larpcity/larp/pull/2458). It changes a single existing test. The worker and [#2818 at 3c34ea67](https://github.com/larpcity/larp/pull/2818) also merge cleanly on the same main `35746f06` into tree `f4fa1c29`. The only two changed files relative to this main snapshot are the audio and XMA modules. [Source pins and digests](reference/sources.tsv)

## An independent check for forward progress

The serial and two-worker paths can both stop after eight blocks and still agree byte for byte. The existing test passes that controlled fault. The [strengthened test](pcm-progress.patch) fails at read 5, slot 0, after joining both workers. This is a test sensitivity experiment. The unmodified implementation did not stall here.

The serial path and then the two worker partitions each fill four blocks per slot before any read. Every later read releases one block. With six slots and 60 single-block reads, the test checks 61 snapshots per slot. After read `k`, the oldest block is `k % 4`. Read the ring from there to the end and then from the start, and the samples must match seeded blocks `k..k+4` in that order. The original serial-to-worker check and the final full-buffer comparison remain in place.

[390 isolated processes](reference/boundaries.tsv) applied the same change on both paths. We stopped output, flipped the first low bit of the block, or flipped the final sign bit at each zero-based block from 0 to 63. The extended check caught all 192 affected cases at round `max(0, block - 3)`. Index 64 is just past the last block and passed in all six controls. The original test caught the completely silent stop at index 0. Its schedule reads before filling, so its later block positions do not have the same coverage. A pass at those positions can also mean a block was never visited.

The [separate wake probe](wake-boundary.patch) intercepts the read notification in a test thread and uses a local two-worker wake set. On the prior worker commit `3aa17d6b` it reports a wake for an unallocated context. On `5857cebf`, no array, the first out-of-range index and the maximum index all leave the set clean. Valid slots 0 and 3 target the expected workers, including a zero-count read on a valid slot. This checks routing, with neither worker parked. It does not measure wake latency. The hook is confined to the experiment and absent from the test commit.

## Builds and controls

| Snapshot | Native formats | Native audio, plain / diagnostics | Windows GNU formats | Windows GNU HLE |
| --- | ---: | ---: | ---: | ---: |
| Main | 88 | 27 / 27 | 88 | 590 |
| #2458 | 88 | 30 / 30 | 88 | 593 |
| #2818 | 91 | 27 / 27 | 91 | 590 |
| Both heads | 91 | 30 / 30 | 91 | 593 |
| #2458 with progress test | 88 | 30 / 30 | 88 | 593 |
| #2458 with progress and wake checks | 88 | 31 / 31 | 88 | 594 |
| Both heads with both checks | 91 | 31 / 31 | 91 | 594 |

Counts are passes in serial libtest runs. [All 43 successful suite invocations](reference/suites.tsv) include the older SIMD benchmark input on Linux and the repeated worker baseline. The upstream comparison used rustc 1.100.1. Candidate tests and the worker baseline were compiled with the repository pin 1.98.1. Clippy on the native audio tests with diagnostics reported the same three existing warnings in the worker and patched runs. Windows binaries ran in Wine 11.0 Staging, with synthetic inputs, on an AMD Ryzen 9 9955HX. [Three sensitivity controls](reference/controls.tsv) also check the specific expected failures. [20 additional cases](reference/scalar.tsv) ran under QEMU 10.2.1 with AVX2 confirmed off. These use actual decoding and worker checks without relying on an AVX2-only test that can return early.

## SIMD fixture refresh and timing

The [fixture comparison](fixtures/README.md) traces 125 and 224 consumed bits in the refreshed mono and stereo inputs, with two trailer bits. It checks non-byte-aligned continuation, PCM, overlap carry, signed input counts, and the distinct DSP test frame. The 9-pair rounding control distinguishes the original buffered implementation from the corrected one even when ordinary decoded samples agree.

The following results use the updated `3c34ea67` benchmark, release profile, one pinned logical CPU, and six independent processes per platform. Each process reported the upstream median of five alternating rounds of 20,000 iterations. The [24 process reports](reference/measurements.tsv) include another six per platform for the parent. No workload was taken from a game.

| 512-sample decoder | Scalar µs | AVX2 µs | Median reported ratio | Range across processes |
| --- | ---: | ---: | ---: | ---: |
| Linux mono | 2.055 | 1.300 | 1.580× | 1.58–1.59× |
| Linux stereo | 4.005 | 2.410 | 1.660× | 1.66–1.67× |
| Wine mono | 2.770 | 1.380 | 1.995× | 1.98–2.01× |
| Wine stereo | 5.500 | 2.575 | 2.140× | 2.13–2.14× |

Times and ratios are summarized separately from rounded console output. [Full medians](reference/medians.tsv) include overlap and PCM alone. The two revisions have the same production decoder. The input refresh changes which samples the test exercises. Other work ran on separate logical CPUs during timing, so small cross-run differences should receive little weight. These measurements exclude worker scheduling, mixer and device output, and game performance.

## Reproduce

Run these lightweight checks from the extracted experiment directory.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B report.py
python3 -B timings.py
```

For a full replay, use a clone with all [listed Git objects](reference/sources.tsv) and [DSP comparison objects](fixtures/evidence/provenance.json). Install Python 3.11+, Bash, jq, Xvfb, qemu-x86_64, a Windows GNU cross linker, Wine and both Rust toolchains with Linux and Windows GNU standard libraries. Cache the locked Cargo dependencies first. The run used the POSIX MinGW linker with static linkage and uuid, one initialized disposable Wine prefix, and no device for the HLE tests. The scripts use new export directories with separate Cargo targets. Select scratch storage with several GiB available.

```sh
export XMA_WINEPREFIX=/path/to/disposable-prefix
export XMA_WINE=/path/to/wine
export QEMU_X86_64=/path/to/qemu-x86_64
export BENCH_CPU=10
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
bash replay.sh /path/to/larp /path/to/new-scratch-directory
```

Use `XMA_MEASUREMENT_HOME` and `XMA_PINNED_HOME` if the two Rust versions live in separate rustup homes. The scripts compare source identities, exact test counts, selected tests and fault outcomes. Executable hashes and timing can differ on another host. The clean trial merge can write unreferenced Git objects. No branch, index or working files are changed.

AI-assisted. Cache: NONE.
