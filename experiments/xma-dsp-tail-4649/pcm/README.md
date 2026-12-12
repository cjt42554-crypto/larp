# Stereo PCM rounding across the AVX2 tail

The reported nine-pair witness uses left `f32::from_bits(0x3ca0_2000)` and right `-f32::from_bits(0x3ca0_2000)` at each position. Scaling by 32,768 gives `+640.5` and `-640.5` exactly. The scalar PCM rule rounds both ties away from zero, giving `(641, -641)`. The older buffered AVX2 loop uses `_mm256_cvtps_epi32`, which rounds these ties to even under the default MXCSR. Its scalar remainder uses the scalar PCM rule. [Review witness](https://github.com/larpcity/larp/pull/4649#pullrequestreview-6311827897)

| Source | First eight pairs | Ninth pair | Production scalar reference | New regression |
| --- | --- | --- | --- | --- |
| PR 4649 `f21a0d60205695cc03ee99715e7e8bba13082cec` | `(640, -640)` | `(641, -641)` | `(641, -641)` throughout | Fails at 9 pairs |
| Buffered fix `86471f994acbd0e5bdb2e668bf298663e8b0edc8` | `(641, -641)` | `(641, -641)` | `(641, -641)` throughout | Passes |
| PR 2818 `06e452d9de222c1e224c3f56ea218608aed0d3d6` | `(641, -641)` | `(641, -641)` | `(641, -641)` throughout | Passes |

In all three builds the runtime dispatcher matched its direct AVX2 helper at lengths 7, 8, 9, 10, 15, 16 and 17. This includes a scalar-only input, complete groups, scalar remainders of one, two and seven pairs, and a remainder following two groups. The two fixed quantizers matched the production scalar reference in every case. The older buffered AVX2 path differed on each vectorized pair and matched the scalar reference in each remainder. [Measured PCM](evidence/pcm.tsv)

## Existing coverage

The fixed commit's full-frame regression compares complete 512-pair decoded frames with the scalar helper. A 512-pair append fills whole eight-pair groups. Its broader PCM test uses 4,113 pairs, so it exercises a one-pair tail, with the exact half steps `±640.5` assigned to left indexes 12 and 13 inside a vector group. The right lane values at those indexes come from the waveform and the final pair comes from the end of the waveforms. The new test supplies the same signed half steps to every pair in a single call, including the final pair. Both existing fixed tests passed. The older buffered broad test also passed with its permitted 1 LSB difference. [Fixed run](evidence/4649-fixed.txt) · [Original run](evidence/4649-head.txt)

## Test-only patch and repeat run

The patch adds one test inside `crates/larp-formats/src/xma.rs`, based on `86471f99`. Its first case is the exact nine-pair witness. The supporting lengths use the same two signed values through the production entry point. [Patch](evidence/stereo-tail-test.patch)

Run the verification from this directory on Linux x86-64 with AVX2 and the installed Rust 1.100.1 toolchain. Set `RUSTUP_HOME` to the absolute toolchain root and point the first argument at a local checkout containing the three pins.

```sh
RUSTUP_HOME=/absolute/path/to/rustup taskset -c 23 \
  python3 -B verify.py /path/to/larp ./reproduced
```

The runner extracts each revision's XMA source and tables into its own temporary folder, compiles a standalone libtest binary, and checks the exact test names and result lines. The diagnostic compares real dispatcher and AVX2 calls against the buffered scalar helper or the PR 2818 dispatcher with its test-local scalar override. It checks the active rounding mode and records numerical output for each length. The execution covered Linux AVX2 with default round-to-nearest-even MXCSR on logical CPU 23. [PR 2818 run](evidence/2818-head.txt) · [Compiler](evidence/compiler.txt)

## Library and scalar-dispatch cross-check

[formats.sh](formats.sh) extracts the full formats library at each pin and applies its exact test-only patch. The AVX2 buffered head has a deliberate failing assertion at nine pairs. The script checks that all eight vector pairs differ from the ninth and that just this one test fails. It checks the corrected version and #2818 for a passing assertion. The QEMU pass disables AVX2 and runs the new test alone. It uses the regular runtime dispatcher. [Recorded totals](evidence/library.tsv) include the source hash after applying the boundary test.

```bash
export QEMU_X86_64=/path/to/qemu-x86_64
export XMA_WINE=/path/to/wine
export XMA_WINEPREFIX=/path/to/disposable/prefix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
bash formats.sh /path/to/larp ./crate-output
cmp ./crate-output/library.tsv evidence/library.tsv
```

Use an installed Windows GNU Rust target and Xvfb. Omitting the Wine or QEMU environment settings skips the respective target, which also changes the table. The [new test commit](https://github.com/cjt42554-crypto/larp/commit/933322164bee3a409a7911078dffcae398bb9440) on the buffered fix has no production edits.
