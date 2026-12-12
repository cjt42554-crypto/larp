# Dense partition accumulation experiment for #4649

The dense 1024-partition candidate had paired median ratios of 0.957–0.985× against main with #2264 across two cores and two executable targets. Thirty-two of forty pairs favored main, and every configuration's pair range included parity. The first experiment below changes how the candidate groups partitions during the multiply-accumulate. The second tests the ring traversal with partition grouping fixed. [Convolution review](https://github.com/larpcity/larp/pull/4649#pullrequestreview-6311827897)

## Comparisons

Each arm starts at shreezzz's #4649 head `f21a0d60205695cc03ee99715e7e8bba13082cec`. Both patches apply independently to that head and touch the dense part of `convolve_partitions_avx2_fma` in `convolution.rs`.

| Arm | Dense multiply-accumulate | Dense ring traversal |
| --- | --- | --- |
| `paired-split` | Existing two partitions per pass with one-partition tails | Existing split at wrap |
| `single-split` | Existing one-partition intrinsics for every delay | The same two descending segments |
| `single-wrapped` | The same one-partition intrinsics | One loop with the existing `ring_slot` for each delay |

1. Compare `paired-split` against `single-split`. Fewer regressions with `single-split` would support an effect of grouping two partitions per pass on this workload. The grouping changes accumulator load and store frequency, instruction scheduling and the number of streams in a bin loop.
2. Compare `single-split` against `single-wrapped`. A difference here would implicate ring traversal at one partition per pass. The compiler can optimize the wrapped index in different ways. A result for this pair describes that one-partition regime.

The IR constructor, sparse accumulation, scalar fallback, FFT, gain ramp, and submission are identical in source across all three arms. The 1024 sparse case is a control for whole-binary layout and run-to-run effects. A change in its timing warrants checking those effects before attributing a comparable change in the dense case to the dense loop. The traversal estimate applies to the one-partition regime.

## Numerical conditions

In both variants, delay 0 uses the same fused complex product as the first contribution in `convolve_init_2_avx2_fma`. Later real contributions apply FMA for `x.re * h.re` and then FNMADD for `x.im * h.im`. Imaginary contributions apply two FMAs in the same order as the paired kernel. The output of each intrinsic is already binary32, so the extra accumulator store and reload do not add rounding. Every bin sees contributions in ascending delay order.

For the split traversal, delay `k` reads slot `head - k` when `k <= head` and `n + head - k` after wrap. The unsplit traversal calls the existing function with the same mapping. All reads stay inside the original `head < n == ring.len() == ir.len()` contract. The two patches reuse the existing unsafe block and alignment requirements.

The shared test `density_probe::dense_accumulation_is_bit_exact` compares the exercised dense arm with the one-partition FMA kernels indexed by an independent modulo expression. It checks 210,944 real and imaginary binary32 components over 103 ring layouts, including all heads for the small sizes and targeted heads on either side of the 1024-partition size. The test requires AVX2 and FMA. The runner also executes each build's DSP tests and compares all 16 numerical-error rows from the existing independent time-domain oracle before timing.

## Prepare and run

`prepare.py` creates the three standalone source projects and saves a SHA-256 receipt per arm. It only reads local Git objects and the frozen harness. The three projects share the frozen production entry points and probe sources, the same main release profile, and the added test. The original XMA fixture remains disabled in the extracted harness.

```sh
python3 -B prepare.py /path/to/local/larp /path/to/frozen/dsp-harness ./projects

# With the existing Rust 1.100.1 toolchain and a scratch target directory.
# Repeat for paired-split, single-split, and single-wrapped.
export RUSTUP_HOME=/absolute/path/to/existing/rustup
export RUSTUP_TOOLCHAIN=1.100.1
arm=paired-split
cargo +1.100.1 build --release --offline \
    --manifest-path "./projects/$arm/Cargo.toml" --target-dir "/path/to/targets/$arm"
cargo +1.100.1 test --release --offline --no-run --message-format=json \
    --manifest-path "./projects/$arm/Cargo.toml" --target-dir "/path/to/targets/$arm"
```

The regular executable is `release/dsp-probe` inside the target directory. Cargo's test artifact JSON gives the test executable path. Use the same profile and toolchain flags for all arms. For Windows GNU, add `--target x86_64-pc-windows-gnu` to both builds and use the resulting `.exe` paths. A Wine run can pass `--launcher /path/to/wine` to the comparison command.

```sh
python3 -B compare.py ./projects/frozen-run.py ./first-pair --cpu 18 \
    --control-source ./projects/paired-split/source.json \
    --control-bin /path/to/paired-split/dsp-probe \
    --control-tests /path/to/paired-split/test-executable \
    --candidate-source ./projects/single-split/source.json \
    --candidate-bin /path/to/single-split/dsp-probe \
    --candidate-tests /path/to/single-split/test-executable
```

For the second comparison use `single-split` as control and `single-wrapped` as candidate. The collector keeps the original `main` and `pr4649` TSV labels. Read `comparison.json` for the control and candidate labels and their binary hashes.

`compare.py` uses the frozen collector's paired timing, checks, output format, and ratio calculations. The defaults are ten pairs per case with equal numbers of each launch order, on one logical CPU. Each arm uses a fresh process, the same seeded history, sixteen warmup submissions, and seventy-five timed blocks. Keep all pairs and compare medians and observed ranges. Carry over the original sparse control at the same size and block count. The original main vs PR comparison provides the baseline magnitude separately from these within-PR pairs.

## Size and ring-position controls

The [paired runner](measure.sh) measures 896, 1023, 1024, 1025 and 1152 dense partitions at 75 blocks, with 1024 partitions at 75% active as a control. A separate 1024-block timing window covers an entire turn of the ring for both dense and 75%-active cases. The original short window follows 16 warmup blocks. It reaches heads 15–89 with 1024 partitions. Neither program measures cache misses or instruction stalls.

For a local repeat, the [compiler wrapper](compile.sh) takes a prepared projects folder, a new binary directory and an optional target. It uses Bash and jq. The [measured results](../README.md) were collected with the same release profile on both targets. The command below starts from this folder, using one of the measured CPU IDs. Substitute an available logical CPU on your host.

```bash
python3 -B prepare.py /path/to/larp ../../dsp/harness ./prepared
bash compile.sh ./prepared ./bin
bash measure.sh ./prepared ./bin ./native-18 18
```

For the Windows GNU run use `bash compile.sh ./prepared ./win x86_64-pc-windows-gnu` with an existing MinGW linker. Set `WINEPREFIX` to an initialized disposable prefix, `WINEDEBUG=-all` and `DENSITY_WINE` to an absolute Wine executable path. Use `xvfb-run -a bash measure.sh ./prepared ./win ./wine-18 18`. The two timing outputs are named `windows` for the short intervals and `rotation` for the full delay-ring turn on **both** targets. Each target and CPU combination contains both intervals. Each repeat starts fresh processes. Per-run receipts include the mapping from control and candidate aliases to the actual two source variants.

All six production probes and six test executables built successfully. The 64 bitwise checks passed. The offline [audit](../audit.py) recalculates the paired comparisons from the archived measurements.
