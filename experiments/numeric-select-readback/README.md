# Scalar masks, compute lane order and first-lane reads

**A numeric SGPR may hold one bit per lane.** A wave64 select with `s2 = 0` and `s3 = 0xffffffff` should choose 13 for lanes 0–31 and 29 for lanes 32–63. On a 32-lane RTX, the original optimized program returned 13 for all 64. The [correction at 06e8798f](https://github.com/cjt42554-crypto/larp/commit/06e8798f3e9c76b8ba8e75fde53cc263900c2fde) preserves the two words and keeps the selected value out of two uniformity proofs. The [three-file patch](consumer/tested.patch) applies to [83dd1af6](https://github.com/larpcity/larp/commit/83dd1af615c19d35ec785069f89cf1d80f44560e).

There is a **separate** pre-existing error when a comparison feeds a select followed by a first-lane read and no other operation has requested the console layout. This bundle keeps the narrowed numeric fix and an experimental extension distinguishable throughout. AI-assisted. Cache: FULL for emitter changes.

## Minimal test and clean comparison

- [Guest assembly](probe.s) selects 13 or 29 using `s2` for wave32 and `s[2:3]` for wave64. The generated programs write each result to its own byte offset. The [input generator](probe.py) uses clang's GFX1036 assembler for both wave sizes. Output strings use `0` for 13 and `1` for 29, in ascending guest-thread order. The runner rejects other values.
- Before the fix, a debug build could reach `cross_lane` without `console_lanes`. An optimized build could use the same low word twice. The low-level [bit selection](https://github.com/larpcity/larp/blob/83dd1af615c19d35ec785069f89cf1d80f44560e/crates/larp-shader/src/emit/lower.rs#L9111-L9141) already supports high bits. The scan needed to account for masks whose only consumer is a select. It now follows tracked conditions through the existing mask walk and includes the numeric fallback. A simple per-lane comparison followed by a select alone retains the original unpinned layout.
- A shared mask can select different values. For example, when the high word is all ones and the low word is zero, a subsequent `v_readfirstlane_b32` should broadcast 13 to both halves. Correcting the layout alone still let a select with inline data or a reused destination look uniform. The two analyses now exclude an untracked numeric selector from this inference. The default tests check both proofs, the comparison control and the emitted wave bounds. [Tests without the fix](consumer/tests.patch).
- On the clean library build the new opt-in test failed with **lane 32 returning 29 rather than 13** on the uncorrected RTX for `lo=80000001, hi=00000006`. It passed on the corrected debug and release builds on each device, with both direct results and first-lane broadcasts checked. The uncorrected Radeon passed this focused test. [Physical runs](consumer/results/gpu-test.tsv) · [Default tests](consumer/results/windows.tsv).

| Windows GNU via Wine | Original passed / failed / ignored | Corrected passed / failed / ignored |
| --- | ---: | ---: |
| Radeon, RADV 26.2.4 | 284 / 4 / 6 | 286 / 4 / 7 |
| RTX 5060 Laptop, 620.73.4 | 287 / 1 / 6 | 289 / 1 / 7 |

Every one of the 294 existing named tests kept its status per adapter. The two additional default tests passed and one additional test is opt-in. The baseline failures are outside this change. On Linux with Rust 1.100.1 the test-only delta reproduced two failures. With the full correction, `cargo test -p larp-shader --tests` gave 256 passed, 0 failed and 6 ignored. The hardware builds used Rust 1.98.1, Windows GNU under GE-Proton11-16 and VKD3D-Proton. The cards were the integrated Radeon `1002:13c0` and RTX `10de:2d59`. Each process selected a single Vulkan ICD.

## Controlled reads

The first pass used `8a86de91`, [direct outputs](results/reads.tsv) and [390 translation records](results/shaders.tsv). Baseline release had 3,645 wrong words, all on the RTX in guest64 with the 32-lane host setting. The preliminary layout patch fixed the direct samples, with 120,960 correct release and 40,320 correct debug words. **That first pass did not test a consumer of the selected result.** The next study adds those consumers. [select.patch](select.patch) is only the intermediate control.

### Expanded study on 83dd1af6

Each build covers two fresh processes per adapter, two group sizes (64 and 128), and seven input triples per program. The two-digit groups in `pair` give guest width then host translation setting. Both adapters exercised `3232` and `6432`. The Radeon also exercised `6464`. A requested setting does not prove a physical wave width if the original shader left it unconstrained. See the observed PSV0 bounds in [programs.tsv](consumer/results/programs.tsv).

| Build | Numeric or mixed mask errors / words | Comparison controls, including first-lane reads |
| --- | ---: | ---: |
| [Base release](consumer/results/before-opt.tsv) | 3,966 / 241,920 | 1,536 / 80,640 |
| [Layout-only release](consumer/results/stage1-opt.tsv) | 3,840 / 322,560 | 1,536 / 80,640 |
| [Numeric correction, release](consumer/results/complete-opt.tsv) | 0 / 322,560 | 1,536 / 80,640 |
| [Numeric correction, debug](consumer/results/complete-debug.tsv) | 0 / 322,560 | 1,536 / 80,640 |

The baseline omits two masked-comparison families it could not translate. Its smaller denominator matters. The layout-only failures are restricted to `inline_first` and `inplace_first` in the high half of guest64 on the 32-lane setting. Comparison controls had identical SHA-256 digests and readbacks across all four builds. They expose a separate issue. One old Radeon log had device output interleaved with a start marker. I repeated that entire process. All program and readback lines matched.

[The generator](consumer/probe.py) covers a raw root mask, scalar copy, compare, compare AND mask, constant mask, separately modified upper word, inline data, source/destination overlap, and inline forms of both comparison families. The suffix `_first` adds a first-lane read and broadcast. `_chain` copies through an add of zero before that read. The [capture code](consumer/capture.py) and [second oracle](consumer/verify.py) independently compute the expected bit strings. The 2,280 recorded translations in this study had 108 distinct validated DXIL digests.

### Separate first-lane experiment

[linear.patch](consumer/linear.patch) is an additional experiment on top of the numeric correction. It only considers a terminating straight-line block with complete guest waves, full EXEC, no guest LDS or group barrier and no waterfall reads, outside paired and wave-local modes. A read of a value that the uniformity analysis cannot prove equal may need a specific wave layout. On a split wave it can require the existing exchange between halves. This conservative check can add translation and GPU work. Its cost on larger programs is unmeasured.

With that extra change, [release](consumer/linear/linear-opt.tsv) and [debug](consumer/linear/linear-debug.tsv) each had 0 wrong words in 403,200, including the comparison controls. Only the four combinations `compare_first`, `compare_chain`, `plain_first` and `plain_chain` changed bytecode at the three width settings and two group sizes, or 24 of 180 keys. [Program receipts](consumer/linear/programs.tsv). The experiment covers these straight-line inputs only. Diverging branches, partially active waves, actual title hashes, frame rates and native Windows have no coverage here. The published numeric correction contains no first-lane experiment.

## Reproduction

Use Python 3.12+ and GNU coreutils. The first two commands verify the saved text artifacts offline. The optional Git check needs a clone with `8a86de91`, `83dd1af6` and `06e8798f` plus clang 21. It rebuilds the staged sources and GFX1036 encodings, and verifies that the files actually measured match the fork commit.

```bash
set -euo pipefail
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
python3 -B verify.py "$repo"
```

For the small regression alone, use a clean export of `06e8798f`. The default tests run on Linux. On a Windows GNU build run the hardware test alone on a supported SM 6.6 wave32 device. Check the explicit confirmation that both halves matched. A missing device can produce a logged skip.

```bash
cargo test --locked -p larp-shader --lib -- a_select_on_a_numeric_mask a_shared_mask_can_select
cargo test --locked -p larp-shader --lib --target x86_64-pc-windows-gnu --no-run
```

The fully qualified opt-in name is `emit::partial_wave_tests::a_select_in_the_second_half_of_a_wave64_reads_the_high_mask_word`. Pass `--ignored --exact`, the name, and `--nocapture --test-threads=1` to the test executable.

For a full new capture, supply the Rust 1.98.1 Windows GNU target, offline Cargo cache, POSIX MinGW, Xvfb, GNU tar and absolute paths for `SELECT_WINE`, a disposable `SELECT_PREFIX` with native DXGI/D3D12 and the host root mapped to Z, `RADEON_DRIVER`, `NVIDIA_DRIVER`, `DXC` and `DXV`. Set `repo` and a fresh `out` to absolute paths. The test instrumentation explicitly requires the recorded adapters. The collector compares the complete new tables to the published inputs. Different drivers can show different baseline behaviors. The five phases are separable.

```bash
set -euo pipefail
export RUSTUP_TOOLCHAIN=1.98.1
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
for phase in build direct consumers suites collect
do
    bash replay.sh "$phase" "$repo" "$out"
done
```

Only source, test instructions, digests and synthetic output records are included. The captured bit strings are the complete two-valued output of the test programs.
