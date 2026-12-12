# Physical GPU checks for Larp PR #4633

These tests use PR head `7e1d96cdc2730726d36e0b8fe446b0eaceb92a73` and its second parent `2447376c3800e553599b5b6ec4f2ad8c5fa2e3d9` as the base. Rust 1.100.1 built the Windows GNU test harness in separate Cargo target directories. Tests ran on physical Radeon `1002:13c0` with RADV 26.2.4 and RTX 5060 Laptop `10de:2d59` with NVIDIA 620.73.04 under GE-Proton11-16 and vkd3d-proton `020fc9441762f67`. [PR and latest validation request](https://github.com/larpcity/larp/pull/4633#issuecomment-7630959930) · [Adapter and wave-size evidence](evidence/devices.txt)

## Partial-wave FP16 output

Each physical adapter ran 12 full-wave fixtures and 288 masked fixtures on the head. All 768 full-wave results and all 5,820 active masked results per adapter matched the reference. Each of the 12,612 inactive result words retained its sentinel. The reference rounds to binary16 after each addition in the guest's balanced tree. The masks include empty inputs, one lane, sparse lower and upper halves, and cancellation. In 62 vectors, one rounding at the end would return a different result. The tests use finite normal inputs and inactive zeros.

RADV recorded subgroup width 64 for the exact DXIL submissions. D3D12 reported only wave32 support on the NVIDIA adapter. On wave64 the head newly supported eight translations across the direct and retry paths, including the fixture with a live scalar write across a masked branch. On wave32 the existing retry accepts the simple masked shape on both revisions. The scalar-write shape remains refused on wave32. The physical readback fixtures dispatch 64-thread groups. The 128-thread scalar-write case exercises compilation.

The public instruction sequence and initial masks came from EdouardSence. Each of the 28 accepted base and head DXIL variants passed DXV. The 14 physical submissions matched their recorded DXIL hashes, and the corresponding SPIR-V passed Vulkan 1.3 validation. [Initial fixture](https://github.com/larpcity/larp/pull/4633#issuecomment-7584358160) · [Compile matrix](evidence/compile-matrix.tsv) · [Full readback](evidence/full-readback.tsv) · [Masked readback](evidence/masked-readback.tsv) · [Submission hashes](evidence/physical-shaders.tsv)

## Formula synchronization

The runner uses synthetic operation streams and real D3D12 typed UAVs. The two shaders were built with the current production DXC options, including native 16-bit types. The control removes the read-before-write group barrier from the current shader. The head uses two barriers per operation slot. The separate conversion probe measured toward-zero conversion on RADV and nearest-even on NVIDIA for this HLSL path, and the CPU reference used the measured mode for each adapter.

The current formula matched the entire workspace and output in all 12 dispatches of each hazard shape on each card. Removing the barrier caused errors in 9/12 and 12/12 dispatches on Radeon for one and four workgroups respectively. On NVIDIA both counts were 2/12. The runner readbacks name the one-barrier control `prior`. [Single-line control](formula/control.diff) · [Output and workspace results](evidence/readback-summary.tsv) · [Mismatch witnesses](evidence/hazard-failure-witnesses.tsv) · [Validated PSO hashes](evidence/formula-psos.tsv)

Timing used four shapes where both versions matched the CPU reference throughout. Each adapter supplied 1,024 valid pairs across two orders of the fixture list. Dispatch order alternated within each batch. GPU timestamps bracketed each dispatch.

| Radeon, eight groups with long streams | Single barrier p50 / p95 | Current head p50 / p95 |
| --- | ---: | ---: |
| First order | 100.38 / 127.12 µs | 108.12 / 137.57 µs |
| Reverse order | 98.60 / 117.43 µs | 106.12 / 126.02 µs |

Radeon paired medians increased 1.53% to 10.29% in the first order and 5.17% to 10.17% in reverse. The short-stream eight-group case in the first order had a lower p95 despite the positive median change. NVIDIA paired medians were −0.70% to +3.78%, with wide variation on the shortest dispatches. [Timing summaries](evidence/timing-summary.tsv) · [Radeon first order](evidence/radeon-forward-timestamps.tsv) · [Radeon reverse](evidence/radeon-reverse-timestamps.tsv) · [NVIDIA first order](evidence/nvidia-forward-timestamps.tsv) · [NVIDIA reverse](evidence/nvidia-reverse-timestamps.tsv)

## Isolating the replacement

The loader selected the formula replacement across both supported heap variants. In a folder with only that replacement removed, the loader retained the supplied synthetic translation for the formula while still selecting both water replacements and their six static samplers. The folder manifest confirmed that only the two formula DXIL files changed between the two arms. The loader fixture checked 72 routes across 24 fresh processes and also exercised missing interfaces and the global replacement switch. The configured NVIDIA values in this check select loader states without starting a GPU workload. The formula source regression and historical PSO blob scope regression passed. [Folder splitter](loader/split_replacements.py) · [On/off manifest](evidence/single-shader-manifest.json) · [Routes](evidence/loader-routing.tsv) · [Test receipts](evidence/larp-gpu-tests.tsv)

The timestamp comparison measures the extra barrier on a synthetic workload. Whole-frame p50 and p95 and isolated GPU timings with the original guest shader are still open. A gameplay comparison can use the folder splitter on the complete compiled replacement folder and verify the formula selection in each arm.

## Reproduce the checks

Verify the published tables with `sha256sum -c SHA256SUMS` and `python3 -B verify-evidence.py`.

- **Reduction.** Export the source at each recorded revision. Run `python3 reduction/install-probe.py SOURCE` in each source copy and compile with `cargo test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run`. Use a separate `CARGO_TARGET_DIR` for each revision. Run the `emit::buffer_tests::gpu::facial_reduce_probe::compile_matrix` and `emit::buffer_tests::gpu::facial_reduce_probe::physical_outputs` tests with `--exact --nocapture --test-threads=1`. Set `REDUCE_OUT` to a new Windows-visible output folder, `REDUCE_PCI` to the adapter's vendor and device IDs, `REDUCE_WAVE` to 32 or 64 and `REDUCE_MODE` to `full` or `masked`. Under Proton, limit device selection with `VK_DRIVER_FILES`. The driver metadata uses `RADV_DEBUG=shaders` and `VKD3D_SHADER_DUMP_PATH`.
- **Formula.** Run `python3 formula/prepare.py REPOSITORY` after fetching the pinned head. Build the runner with `x86_64-w64-mingw32-g++ -std=c++20 -O2 -static formula/run.cpp -o formula/formula.exe -ld3d12 -ldxgi -luuid`. With `FORMULA_WINE` and an isolated `FORMULA_PREFIX` configured for DXVK and vkd3d-proton, run `bash formula/run.sh ADAPTER STAGE` for each adapter and the stages `probe`, `values`, `hazard`, `forward` and `reverse`. Adapter names are `radeon` and `nvidia` and the scripts pin the PCI IDs of the tested hardware. Run `python3 -B formula/verify.py formula/capture RESULTS` to recompute outputs and timings independently.
- **Loader.** Export the head and run `python3 loader/prepare.py REPOSITORY SOURCE PACKAGES`. This compiles both heaps and installs the test module. Preparation uses the public #349 revision `ed197a60a82fd66a9fe5124c0994af21573d09c1` solely for the sidecar check. Run `python3 loader/split_replacements.py PACKAGES/full PACKAGES/ab`. Compile `cargo test --locked --target x86_64-pc-windows-gnu -p larp-gpu --lib --no-run` from `SOURCE`. Then run `python3 loader/run.py TEST_EXE PACKAGES RESULTS --wine WINE_EXECUTABLE` and `python3 loader/verify.py RESULTS/routing.tsv`.

The offline check also links the per-adapter shader hashes to the final 64-thread compile variants, checks both heap manifests against the loader and formula submissions, and recomputes the mismatch totals from the per-dispatch witnesses. The full GPU buffers are reproducible with the runner. Only decoded lane tables, the first mismatch per affected buffer and the summaries are distributed.

AI-assisted validation.
