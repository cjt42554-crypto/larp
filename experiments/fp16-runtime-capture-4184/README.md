# FP16 GPU histograms for #4184

The pinned [diagnostics source](https://github.com/cjt42554-crypto/larp/tree/8b16cbf3e9adfaf50ec16b720d0c85e1d1e7987c) records the first eligible direct dispatch of four selected compute shaders. It is based on Larp main at `d5d83e63a85c62970a0ddea78c22e15b499e9d16`. The source is ready to build. The patch below reproduces the same tree from its upstream base. [Patch](fp16-runtime-histogram.patch) · [Maintainer request](https://github.com/larpcity/larp/issues/4184#issuecomment-7552372329)

## Apply and capture

Start from a clean checkout of the pinned base above. The production patch has zero lines of surrounding context. Run both commands from the source checkout, using the location of this package for the patch path.

```sh
git apply --check --unidiff-zero ../fp16-capture-delivery/fp16-runtime-histogram.patch
git apply --unidiff-zero ../fp16-capture-delivery/fp16-runtime-histogram.patch
cargo build --locked -p larp --features diagnostics
```

For a capture, set the environment in the same shell that launches Larp. Use the existing game-launch command and keep its usual log.

```powershell
$env:LARP_FP16_WAVE_CAPTURE = '1'
$env:LARP_LOG = 'info'
Get-Item Env:LARP_FP16_WAVE_CAPTURE
Get-Item Env:LARP_SHADER_REPLACE -ErrorAction SilentlyContinue
```

An enabled run logs `FP16 wave capture: one eligible direct dispatch per selected compute program`. The four production hashes are `f8425d3c03df62a0`, `e4576c6eca0f8ce3`, `0709e8356abd9082` and `b22a16a178976e1b`. The probe instruments ordinary translations of those guest programs. If Larp selects a replacement shader, the capture reports `missing` with the reason `ordinary translation replaced or uses diagnostic slot` and the dispatch follows the ordinary runtime path. An unset `LARP_SHADER_REPLACE` uses Larp’s usual replacement selection. Record the switch value and replacement selection associated with the run.

The diagnostic PSO has its own root UAV and bypasses ordinary shader and PSO caches. Ordinary dispatch is the fallback when the diagnostic variant, binding or resources are unavailable.

## Read counts locally

```sh
python3 -B report/report.py /path/to/play.log > wave-summary.json
```

The bundled reporter reads the local text log and validates rows against each window's totals. It preserves missing and incomplete windows and omits their rates. Its output includes only capture fields, recording identifiers and numeric summaries. See [Reporter usage](report/README.md) and [the reporter checks](results/report-verification.tsv).

The successful log event is `FP16 wave capture complete`. Its existing fields include `program`, `list`, `groups`, `queue`, `submission` and `visits`. The histogram version adds `storage="histogram"`, the number of sites, and the totals `hit_waves`, `active_lanes` and `hit_lanes`. Its final field, `wave_histogram`, contains the CSV header `byte_offset,op,wave_width,active_lanes,predicate_hits,waves` and one row per populated bucket. A completed empty window has zero visits, a header-only CSV and undefined hit rates.

The fraction of waves with any predicate hit divides the number of visits with at least one hit by all visits in the window. The lane hit rate divides the number of lane hits by the total number of active lanes observed. Program hash, guest site and actual host width identify each aggregate. A hit reflects the conditional TwoSum decision at the FP32 FMad before narrowing. Exact midpoints can satisfy the predicate while needing zero correction. A host-active lane can evaluate the predicate even when guest EXEC prevents its arithmetic result being committed.

## Collect timings separately

Two uninstrumented source trees provide the comparison on the same upstream revision. Their only difference is the shader lowerer. Both include the optional display of existing GPU timestamp sums. [Full TwoSum source](https://github.com/cjt42554-crypto/larp/tree/e506c73921df3ccdb8a12f25c2ce8b72444f2fcd) · [Boundary-only source](https://github.com/cjt42554-crypto/larp/tree/d1ca4655070ef7b8148e1619780de505855c295b) · [Exact source diff](https://github.com/cjt42554-crypto/larp/compare/e506c73921df3ccdb8a12f25c2ce8b72444f2fcd...d1ca4655070ef7b8148e1619780de505855c295b)

Use identical settings, replacement files, input and scene. Build the arms in different Cargo target directories. Give each arm its own shader and compiled-pipeline cache and warm both before interleaving the runs. The release applications passed independent shader and pipeline checks on both devices. [Release verification](results/release-applications/README.md) For normal title-present frame times, leave wave capture and `LARP_CARD_TIMES` off and run the upstream frame-report tool on the selected UTC ranges. For localized GPU timings, perform a separate interleaved pair with `LARP_CARD_TIMES=1`. The four-zone report reads the existing timestamp sums on each queue. [A/B build and measurement instructions](timing-arms/README.md) · [Zone timing and report instructions](zone-report/README.md)

## Memory and failure behavior

The emitter assigns dense indices to wave-counter instructions that survive its module optimization. Repeated instances of the same guest instruction reuse one index. The two halves of packed FMA have separate keys. Only the layout of the translation form actually selected is used to allocate and read the UAV.

Each site has `W × (W + 3) / 2` counters for a supported wave width `W`, covering one through `W` active lanes and zero through all active lanes hitting. Widths are the powers of two within the D3D12 device’s reported bounds. Every recorded wave supplies its actual width, and an unexpected width invalidates the window. [D3D12 wave capability query](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ns-d3d12-d3d12_feature_data_d3d12_options1) · [WaveGetLaneCount](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/wavegetlanecount)

| Layout | Counters per site | Payload bytes per site | Maximum sites under the byte limit |
| --- | ---: | ---: | ---: |
| Wave32 | 560 | 2,240 | 3,744 |
| Wave32 and wave64 | 2,704 | 10,816 | 775 |

The eight-byte header contains the GPU writer’s program marker and sticky error bits. Each buffer is limited to 8 MiB, with a second limit of 4,096 sites. The GPU UAV, readback and zero upload together have at most 24 MiB of payload per recording. The four-program one-shot policy bounds the aggregate payload to 96 MiB if all four are live at once. The payload grows with static sites and supported widths.

The wave leader increments its bucket atomically. If a 32-bit bucket wraps, the sticky bit rejects the entire window. CPU summary totals use 64-bit arithmetic. A program marker mismatch or readback failure also produces a missing-window event with a reason. Recorded lists keep their own buffers until reset, and readback happens only after the managing queue’s existing fence retires the list. A list discarded before submission, a list abandoned after submission, and a recording repeated before retirement have separate statuses. The events include queue/submission when known. A repeat after retirement keeps valid resources and contributes no second report. [D3D12 queue ownership and fences](https://learn.microsoft.com/en-us/windows/win32/direct3d12/executing-and-synchronizing-command-lists)

## Verified on authored inputs

| Check | NVIDIA RTX 5060 Laptop `10de:2d59`, 620.73.4 | AMD Radeon `1002:13c0`, RADV 26.2.4 |
| --- | --- | --- |
| Normal runtime with 4,097 workgroups | 4,097 wave visits and 4,097 active lanes hit | Same |
| Normal runtime with 12,289 workgroups | 12,289 wave visits and 12,289 active lanes, zero hits | Same |
| Two pending lists and closed-list replay | Reports only after retirement, distinct arithmetic and buckets, one report after replay | Same |
| Counter-wrap negative control | A test-only preloaded bucket wraps on the GPU. Window rejected. | Same |
| Dense vs original per-wave records | All 132 visits in nine wave32 scenarios match | All 132 visits in nine wave64 scenarios match |

The two normal runtime workloads retained every authored arithmetic result. Their generated shaders ran with wave32 on both devices. The independent emitter fixture exercises wave64 on Radeon, including packed halves and partially active waves. The runtime witnesses use VKD3D-Proton `020fc9441762f67+`. [NVIDIA runtime](results/nvidia-sync.txt) · [AMD runtime](results/radeon-sync.txt) · [Raw-to-histogram audit](results/raw-vs-histogram.tsv) · [Wrap evidence](results/nvidia-wrap.txt)

The 18 matching stock and probe-off shader pairs produced identical DXIL and binding metadata. Microsoft DXV accepted all 18 stock-equivalent and 18 instrumented shaders. CPU tests check dense addressing, removal of dead sites, merging duplicate sites, snapshot validity and the recording phases. Both default and diagnostic Windows GNU library builds succeeded. The production diagnostics application built and translated four authored programs offline. The four witness hashes are isolated from the production patch and executable. The shipped application checks were rerun from the canonical production worktree. The GPU and DXV results were collected on its corresponding histogram experiment snapshot. [Validation](results/audit.txt) · [Application checks](results/application/verification.txt)

The runtime and emitter results use synthetic shaders. The four real programs’ workload rates and frame-time measurements remain to be collected on a title run.

## Replay the hardware records locally

With Python 3, run `python3 -B raw-replay/replay.py verify results --self-test` from this package. It reconstructs the original 18 synthetic per-wave readback buffers from their ordered words, checks all 18 recorded SHA-256 digests, and compares their 264 visits against the measured histograms bucket by bucket. The negative controls alter an active record, exchange two records without changing their histogram, and alter a histogram bucket. [Ordered words and original checksums](raw-replay/README.md)

## Reproduce

1. In a clean checkout named `src` beside this README, run `git apply --check --unidiff-zero ../fp16-runtime-histogram.patch` and `git apply --unidiff-zero ../fp16-runtime-histogram.patch`. Make another source copy named `src-witness`.
2. From the package directory, generate the four authored containers and their UTF-8 hash list with `cargo run --locked --manifest-path fixture-generator/Cargo.toml -- authored-fixtures`. The [generator](make-fixtures.rs) uses a public fixture helper from the pinned checkout at `src`. The [locked dependencies](fixture-generator/Cargo.lock) match that checkout. Compare its output with [synthetic-programs.tsv](results/synthetic-programs.tsv).
3. Run `python3 prepare-fixture.py src-witness authored-fixtures/hashes.tsv` and `python3 prepare-emitter.py src-witness`. The witness installer substitutes the four synthetic hashes and adds typed observations and the counter-preload negative control to that copy.
4. Run `bash build.sh diagnostics`, `bash build.sh witness` and `bash build-emitter.sh witness`. On Linux the replay wrappers accept `FP16_TEST_MINGW` (directory containing the MinGW POSIX cross compilers), `FP16_TEST_SYSROOT` (Windows GNU Rust sysroot), `FP16_TARGET_ROOT`, `DXC`, `FP16_TEST_WINE`, `FP16_TEST_PREFIX` (Wine prefix set up for D3D12), and `FP16_TEST_ICD` (the Vulkan driver JSON). The cross-build scripts use Rust 1.99.1 and cached dependencies. The ordinary production diagnostic application can also be built with the native Windows Cargo command above.
5. Run `LARP_LOG=info bash run-witness.sh nvidia sync`, then the `late` and `wrap` modes. Repeat with `radeon` where the device is available. The published hardware recipes check PCI IDs `10de:2d59` and `1002:13c0`. For a different physical adapter set `FP16_RUNTIME_PCI` to its lower-case `vendor:device` and `FP16_EMITTER_PCI` to its hexadecimal device ID. The witness verifies the selected adapter. Restore the reference buffers with `python3 -B raw-replay/replay.py verify results --output append-readbacks`, then run `bash run-emitter.sh 32 gpu` and `bash run-emitter.sh 64 gpu`. Run the same commands in `emit` mode to emit the DXIL without device creation.
6. Run `python3 -B audit-results.py append-readbacks results comparison.tsv --reference results/raw-vs-histogram.tsv` on the newly measured and emitted cases. It checks each measured histogram against the restored buffers and checks the complete measurement and shader fingerprints against the published reference. Pass `--dxv /path/to/dxv` to validate all 36 DXIL files. [audit-results.py](audit-results.py) also accepts the original stock emission directory for byte-for-byte comparisons. Build the full application with [build-app.sh](build-app.sh) and run [check-app-cli.sh](check-app-cli.sh) for the help and offline translation checks.

## Package checks

The [production file manifest](results/production-files.tsv) lists the bytes delivered by the patch. The main [SHA-256 manifest](SHA256SUMS) covers this README, the production patch, the reporter, and the evidence and reproduction files. The zone timing and numerical timing-arm companions each have a separate manifest, verified by their respective scripts.
