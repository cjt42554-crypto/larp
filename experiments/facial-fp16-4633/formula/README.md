# D3D12 FormulaOperation readbacks and barrier cost

The public `0aa7934094794dbf.compute.hlsl` at #4633 head `ddf82b36f` reads operands, synchronizes the thread group, writes results, then synchronizes again before the next slot. Its immediate predecessor `5903fdbb` performs each slot's reads and writes before one trailing barrier. These two unmodified replacement shaders were compiled with the project's Shader Model 6.6 and 1,000,000-slot build settings. [Current HLSL](https://github.com/larpcity/larp/blob/ddf82b36f84396e828125c4bc4c49011db2ec363/shaders/replace/0aa7934094794dbf.compute.hlsl) [Exact comparison](https://github.com/larpcity/larp/commit/ddf82b36f84396e828125c4bc4c49011db2ec363)

## Formula outputs

Each synthetic graph gives every writing lane a distinct destination. The dependency fixture lets one lane read the value from another lane's destination at the beginning of the same slot. The CPU oracle models all reads as a snapshot before applying the writes. Across both adapters and both dependency graphs, every current-head dispatch matched the expected workspace and output, including untouched words. The historical shader can produce either the expected snapshot or a different result. For example, on one Radeon four-group dispatch it returned `0x3c04` at output DWORD 264, where the old operand snapshot and the current shader gave `0x3a38`. [Per-dispatch readback summaries](results/readback-summary.tsv) [Radeon raw comparison records](results/radeon/values-readbacks.tsv)

| Adapter | Dependency graph | Words checked per dispatch | Wrong historical dispatches | Wrong current dispatches |
|---|---|---:|---:|---:|
| Radeon | 1 group | 5,168 | 7 of 12 | 0 of 12 |
| Radeon | 4 groups | 20,528 | 12 of 12 | 0 of 12 |
| NVIDIA | 1 group | 5,168 | 2 of 12 | 0 of 12 |
| NVIDIA | 4 groups | 20,528 | 2 of 12 | 0 of 12 |

The standalone DXC control measures the actual `legacyF32ToF16` conversion on each adapter. At ±(1 + 3/2048), RADV produces `3c01/bc01` and NVIDIA produces `3c02/bc02`. All eight control inputs agree with the respective exact toward-zero and nearest-even models. The formula oracle uses the observed mode for each run. The same input buffers and programs are sent to both adapters. [DXIL operation](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/DXIL.rst) [Radeon control](results/radeon/conversion.tsv) [NVIDIA control](results/nvidia/conversion.tsv)

## Measured GPU time

The timing fixtures have cross-slot dependencies and vary how early individual streams finish. Both versions returned the same complete workspace and output as the oracle before timing and after each timed command list. Same-slot dependency fixtures were used for output verification. Each timed shape has two passes of 64 alternating A/B and B/A samples after 12 warmup pairs per pass. The direct D3D12 queue timestamps bracket one dispatch. The queue's UAV barrier is outside each bracket. The p95 uses an inclusive sample quantile. [Main capture ticks](results/radeon/time-ticks.tsv) [All p50, p95 and paired deltas](results/timing-summary.tsv)

| Main capture | Groups | Historical p50 → Current p50 (µs) | Historical p95 → Current p95 (µs) | Median paired change |
|---|---:|---:|---:|---:|
| Radeon short | 1 | 14.580 → 16.020 | 15.332 → 16.986 | +9.39% |
| Radeon short | 8 | 51.220 → 53.720 | 63.090 → 63.704 | +4.62% |
| Radeon long | 1 | 49.300 → 55.260 | 55.248 → 62.082 | +12.14% |
| Radeon long | 8 | 137.320 → 154.300 | 183.174 → 194.372 | +11.77% |
| NVIDIA short | 1 | 0.816 → 0.800 | 1.013 → 1.056 | −1.72% |
| NVIDIA short | 8 | 8.464 → 8.704 | 10.099 → 10.176 | +0.39% |
| NVIDIA long | 1 | 0.688 → 0.752 | 1.013 → 0.992 | 0.00% |
| NVIDIA long | 8 | 29.696 → 29.728 | 100.077 → 74.525 | 0.00% |

The reverse-order run replicated the Radeon increase, with median paired changes of +6.86% to +13.02% and higher p95 on all four shapes. NVIDIA's long eight-group p95 was 35.550 → 35.466 µs in the reverse-order run and 35.477 → 35.422 µs in the independent audited repeat. NVIDIA's paired medians were near zero across the three captures. The main capture's large NVIDIA p95 difference did not recur. [Reverse Radeon raw ticks](results/radeon/time-reverse-ticks.tsv) [Reverse NVIDIA raw ticks](results/nvidia/time-reverse-ticks.tsv) [Complete audited NVIDIA raw ticks](results/nvidia/time-reverse-audit-ticks.tsv)

The original reverse NVIDIA run stopped on the short one-group test when the runner encountered a timestamp pair that failed its order check. That runner asserted before saving the offending four values or the short one-group capture. The other three shapes have all 128 pairs. The audited repeat retained all four raw timestamps for each pair. All 512 pairs in that repeat passed the order check. [Completion and GPU run windows](results/run-windows.tsv)

## Resource and test scope

- Hardware readbacks used Radeon graphics on Ryzen 9 9955HX, PCI `1002:13c0`, with RADV 26.2.4 and an RTX 5060 Laptop GPU, PCI `10de:2d59`, with NVIDIA 620.73.04. Both used x64 Windows executables under GE-Proton11-16 with VKD3D-Proton `020fc9441762f67+`.
- The shader uses the normal `t252, space1` lookup into an allocated raw read-only table. The constant record is a raw SRV in the shader-visible heap. The two workspace views alias one D3D12 buffer through `R32_UINT` and `R32G32B32A32_UINT` UAVs. Program, control, constant and header views follow the UAV types declared by HLSL. The heap contains 1,000,000 entries and the fixtures address eight populated entries. [D3D12 runner](run.cpp)
- The generated fixtures use one, four or eight groups, 64 lanes per formula stream, and at most three rounds. The largest case uses 32,800 workspace DWORDs, 8,208 output DWORDs, and 212,307 program DWORDs. The oracle checks every destination and packed operand index, decodes the encoded program back to the original graph, and verifies all writes are distinct within a slot. The covered operations are copy, add, subtract, multiply, abs, negation, min and max. The multi-group fixtures exercise both the group's private 4,096-word cache and the typed UAV backing outside it. [Generated sizes and shape limits](results/cases.json) [Encoder and oracle](fixture.py)
- Both captures use 1,024 threads per group and group-wide synchronization. The captured SPIR-V declares no fixed subgroup width and contains no subgroup reduction operations. Head and prior have five and four static group-barrier sites in SPIR-V, respectively. The separate partial-wave FP16 reduction change needs its own wave32 and wave64 fixtures. [Validated PSO identities](results/psos.tsv)
- The test program loads the two DXIL files directly with D3D12 and supplies the synthetic root arguments itself. Ordinary Larp replacement lookup needs the `0aa7934094794dbf.compute.dxil` hash and stage match with replacements enabled and compatible bindings from the existing translated shader. This formula's source has no formula-specific `.interface` sidecar at the tested commit. A game comparison with replacement disabled runs the translated title program. That comparison needs a verified replacement hit and timing of the actual game dispatch. [Larp loader](https://github.com/larpcity/larp/blob/ddf82b36f84396e828125c4bc4c49011db2ec363/crates/larp-gpu/src/shader_replace.rs#L1018) [Replacement binding contract](https://github.com/larpcity/larp/blob/ddf82b36f84396e828125c4bc4c49011db2ec363/shaders/replace/README.md)

## Reproduce

The published TSVs use LF line endings and retain the original numeric fields and row order. The harness and captured tables are source-only. Building requires DXC with `dxv`, a MinGW C++20 compiler and Python 3. Windows D3D12 fixture results can be repeated through a prepared VKD3D-Proton prefix with the corresponding Vulkan ICD.

```sh
sha256sum -c SHA256SUMS
bash build.sh ./build
export FORMULA_WINE=/path/to/wine
export WINEPREFIX=/path/to/prepared/prefix
export VK_DRIVER_FILES=/path/to/radeon_icd.json
for mode in probe values time time-reverse; do
    bash capture.sh ./build ./captures radeon "$mode"
done
```

Repeat using `nvidia` and its ICD. If an adapter has a different PCI ID, pass `FORMULA_PCI=VVVV:DDDD`. The C++ runner verifies that it opened the specified physical adapter and that the needed typed UAV formats are supported. The `probe` stage chooses the model used by the remaining stages.

```sh
python3 -B verify.py ./captures ./verified
```

The offline verifier rebuilds the exact rational oracle, checks the original binary GPU readbacks and times, then writes new summary TSVs. The included checksums identify the retained source, the TSV data and the binary readback digests. The two saved DXIL containers passed Microsoft DXV, and their captured Vulkan modules passed `spirv-val --target-env vulkan1.3`.
