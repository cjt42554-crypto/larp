# Reproducing the stereo XMA study

## Audit the saved results

From the bundle root with Python 3.12+ and GNU coreutils, run the following commands. These checks use only the included files.

```bash
set -euo pipefail
sha256sum --check --quiet SHA256SUMS
python3 -B verify_four.py
(cd contrast && python3 -B -m unittest test_analyze)
```

[verify_four.py](verify_four.py) checks both sets of 16 build receipts, the four sources, the fixture and probe overlays, all 768 process-to-binary references, the scheduled variants and every derived table. It regenerates the 60 paired summary rows, checks the 64 dispatch runs and verifies the recorded PCM smoke. [crosscheck.py](contrast/crosscheck.py) independently calculates paired deltas for process CPU, first-block P95 and last-block P95. Its 720 direct comparisons and 180 summary rows per acquisition are a subset of the full [analysis](contrast/README.md).

Each recorded refill process generated per-slot releases and publications. The raw gzip streams were replayed locally and are represented here by [first](four/factor-inputs.tsv) and [second](repeat/factor-inputs.tsv) SHA-256 receipts. The aggregate tables support paired analysis. They cannot reconstruct individual event timestamps. Use the capture recipe below to obtain new raw streams. The distribution contains no audio extracts or executables.

## Environment

The measurements used a Ryzen 9 9955HX on Linux, release Rust 1.100.1 x86-64 native and Windows GNU via GE-Proton11-16 in Xvfb. Each timed probe was pinned to logical CPUs 4–7. The requested runtime options were `LARP_AUDIO_LOCK=0` and `LARP_XMA_PRIORITY=1`. Scheduling priority in a native Windows environment was not measured. The machine ran some compilation and verification work on other logical CPUs. This design controls the assigned cores and comparison order, without isolating shared caches, frequency or power.

Set `repo` to an absolute path for a Git clone with [the baseline](https://github.com/larpcity/larp/commit/35746f06691f80007b0e9f7753aaadeacc196983), [the worker head](https://github.com/larpcity/larp/pull/2458/commits/5857cebf8d2724876c358f0f852a1095c274a86e) and [the AVX2 head](https://github.com/larpcity/larp/pull/2818/commits/3c34ea6766d01a0a26b62dc8885d373018df0b37). The [builder](build_four.py) checks the clean merge tree and compares the relevant paths between each pair. It assembles disposable source exports of the audio test tool, the pinned formats crate and the production audio module. No title data, save files or game install are needed.

Install the Rust Windows GNU target, an offline Cargo cache, POSIX MinGW cross tools, Xvfb and an AVX2-capable host. Use a fresh absolute `out`, export `WINE` with the absolute path of the compatible Wine executable and `WINEPREFIX` with a disposable initialized prefix. The full run requires a writable output device with space for raw per-event traces.

## Recapture both acquisitions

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
for trial in first repeat
do
    build="$out/build-$trial"
    data="$out/data-$trial"
    python3 -B build_four.py "$repo" "$build"
    taskset -c 4-7 xvfb-run -a python3 -B factor.py "$build/stock" "$build/simd" "$data"
    xvfb-run -a python3 -B factor.py "$build/stock" "$build/simd" "$data" --recheck
    python3 -B contrast/analyze.py "$data/factor.tsv" --out "$data/analysis"
done
python3 -B contrast/crosscheck.py "$out/data-first" "$out/data-repeat"
```

The plain binary attaches only the consumer harness to the audio module. The observed binary adds a [release and publication probe](refill/build_refill.py) with a [bounded trace buffer](refill/refill.rs). It records when the consumer accepts a read, skips the initial ring prefill, and pairs the accepted vacancies with their corresponding publications in order. The phase ends before draining the final refills. The observer retains these late publications to avoid dropping the last observations. Only the separate plain samples contribute to reported process CPU comparisons.

`factor.py` can resume an interrupted capture by verifying existing individual records in that output folder. `--recheck` requires the complete schedule, validates saved observations and compares the regenerated summaries and digests. A fresh run can produce different costs or block delivery. Preserve the raw streams for its own audit.

## Check actual SIMD dispatch separately

Run this in the same environment. The [counter harness](dispatch.py) wraps the overlap, mono and stereo AVX2 entry points. It also runs with the scalar path forced, using separate binaries from all timing work. An idle control and three active slot layouts are included for both voice counts.

```bash
set -euo pipefail
d="$out/counts"
mkdir "$d"
python3 -B dispatch.py "$repo" "$d/count-linux"
python3 -B dispatch.py "$repo" "$d/count-wine" --target x86_64-pc-windows-gnu
bash dispatch.sh "$d"
python3 -B dispatch_audit.py "$d/dispatch" "$out/dispatch.tsv"
```

See the [PCM preflight](pcm/README.md) for the exact ring byte count, the separate two-frame worker smoke and reference evidence.
