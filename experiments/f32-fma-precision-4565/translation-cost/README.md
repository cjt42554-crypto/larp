# FP32 precise-call reach and CPU translation cost

Baseline `aad75b9e7399280b8c1227e45706cc50b20812e0` and candidate `0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449` were built independently with Rust 1.99.1 using the workspace's release profile. Five synthetic compute shaders used root constants, a descriptor-table UAV and dynamic, per-thread output addresses. The fixtures enter the production native IR builder and translation pipeline. The outer Xbox container parsing, persistent cache and graphics driver pipeline creation are outside the timed region.

## What changes in the emitted shader

| Fixture | Arithmetic | Newly marked FMad calls | DXIL bytes, baseline → candidate |
| --- | --- | ---: | ---: |
| `fmac4` | Four `v_fmac_f32` operations | 4 | 2,784 → 2,836 |
| `fma16` | Sixteen `v_fma_f32` operations | 16 | 2,952 → 3,068 |
| `mixed8` | Four fused operations, including `v_fmamk_f32` and `v_fmaak_f32`, interleaved with ordinary nonfused arithmetic | 4 | 2,852 → 2,908 |
| `unfused` | Ordinary `v_mac_f32`, `v_mad_f32`, `v_mac_legacy_f32`, and separate multiply/add | 0 | 2,748 → 2,748 |
| `integer` | Integer XOR and AND operations sharing the same resource layout | 0 | 2,692 → 2,692 |

Removing just the `!dx.precise` attachments from the text disassembly makes the `@main` bodies identical for all five pairs. The unfused and integer containers match byte for byte. Microsoft DXV 1.10.2611.19 accepted all ten containers without changing their bytes. [Call counts and SHA-256](final-results/reach.tsv)

Five existing image-load tests also passed in both revisions. Their emitted DXIL was byte-identical for ordinary integer and floating-point loads, a mip load, a sparse component mask and a branch with a phi. DXV accepted every captured container. The candidate's targeted test of FMA, FMAC, FMAMK, FMAAK, MAD and MAC also passed. These test executables ran under Wine to provide the Windows library symbols required by the upstream test harness. The selected tests emit or inspect DXIL on CPU. [Existing test output hashes](final-results/upstream-tests.tsv)

An upgrade changes the existing persistent translation cache's build key because it hashes translator source files, including the changed emitter files. This applies even to the two byte-identical control shaders. Cache miss impact was outside the benchmark. [Translator source list](https://github.com/larpcity/larp/blob/aad75b9e7399280b8c1227e45706cc50b20812e0/crates/larp-shader/src/lib.rs#L68-L100) · [Translation cache build key](https://github.com/larpcity/larp/blob/aad75b9e7399280b8c1227e45706cc50b20812e0/crates/larp-gpu/src/shader_cache.rs#L44-L71)

## Translation timings

Each fixture ran in 24 fresh process pairs on logical CPU 31 of an AMD Ryzen 9 9955HX under Linux 7.0.0-44. The lab alternated baseline-first and candidate-first order, 12 pairs each. Cold measures the first translator call after constructing the input in a fresh process. Warm measures 512 translator calls after 16 warmup calls. Both include GFX10 IR construction, resource and I/O analysis, and DXIL emission. OS filesystem pages were not flushed. The environment uses the default translator optimizer.

| Fixture | Warm medians, baseline → candidate | Warm paired median change and p10–p90 | Cold paired median change and p10–p90 |
| --- | ---: | ---: | ---: |
| `fmac4` | 40.910 → 41.305 µs | +0.94% [−0.76%, +2.86%] | +0.43% [−2.36%, +12.52%] |
| `fma16` | 52.857 → 53.556 µs | +1.60% [−0.04%, +2.77%] | −0.47% [−23.03%, +11.72%] |
| `mixed8` | 45.121 → 45.183 µs | +0.03% [−2.11%, +1.48%] | +1.12% [−25.40%, +24.11%] |
| `unfused` | 41.994 → 41.834 µs | −0.34% [−1.05%, +0.63%] | +0.97% [−26.20%, +8.65%] |
| `integer` | 41.853 → 41.796 µs | −0.05% [−1.13%, +0.68%] | −4.47% [−27.15%, +5.64%] |

The fused fixtures change by at most **0.70 µs** in warm median translation time in this run. Every cold paired p10–p90 interval includes zero, and the order-specific cold medians vary. These measurements cover only the five synthetic compute shaders. [Raw pairs](final-results/pairs.tsv) · [Per-order medians](final-results/summary.tsv)

## Reproduce

The harness creates a disposable source tree and a separate Cargo target for each revision. Point `F32_COST_SOURCE` at a local Larp repository containing both commits. Run the reach checks with Microsoft's `dxc` and optionally `dxv` on `PATH`. `measure.py --cpu` can select another available logical CPU.

```sh
export F32_COST_SOURCE=/path/to/larp
bash build.sh base
F32_COST_CANDIDATE_SHA=0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449 bash build.sh candidate
python3 measure.py --cpu 31 --pairs 24 --repeats 512 --output recheck
python3 reach.py --results recheck --dxv dxv
```

The optional upstream test check needs a Windows GNU Rust sysroot, MinGW and an existing Wine prefix. Supply `F32_COST_SYSROOT`, `F32_COST_MINGW` (the directory containing the tools), `F32_COST_WINE` and `F32_COST_WINEPREFIX` to identify those tools in another workspace.

```sh
python3 suite.py base --source "$F32_COST_SOURCE"
python3 suite.py final --source "$F32_COST_SOURCE"
python3 suite.py compare --dxv dxv --table recheck/upstream-tests.tsv
```
