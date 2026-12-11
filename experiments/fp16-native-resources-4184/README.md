# Native GPU resources for the #4184 timing kernels

On physical Radeon `1002:13c0` with RADV 26.2.4 and ACO, the boundary-only TwoSum version used **24 VGPRs instead of 32** in both wave64 kernels. The compiler reported the same **108 SGPRs**, **16 wave64 waves/SIMD as a static limit**, zero spills, zero LDS, and zero scratch for both implementations. The boundary-only version increased native code size by about **50.4%**. The kernels come from the earlier synthetic timing of one dependence chain and four accumulators, each with 32 packed fused multiply-add operations per thread. [Timing, source and original DXIL hashes](https://github.com/cjt42554-crypto/larp/tree/d8da739793bf5e04686287aeabb1846e9b1a9c43/experiments/fp16-boundary-and-native/boundary) · [Native resources](native-resources.tsv)

| Synthetic wave64 kernel | VGPRs full → boundary | Native code bytes full → boundary | ISA instructions full → boundary |
| --- | ---: | ---: | ---: |
| One dependence chain | 32 → 24 | 15,616 → 23,488 | 3,043 → 3,734 |
| Four accumulators | 32 → 24 | 15,612 → 23,488 | 3,042 → 3,734 |

The four replays rebuilt the same D3D12 PSOs through GE-Proton11-16 and VKD3D-Proton `020fc9441762f67+`. Each process created one PSO with the original serialized root signature and an exact timing DXIL container. VKD3D's SPIR-V and every native instruction word matched the earlier RADV diagnostic trace byte for byte. The records include the original ISA digests and reported ACO code-and-constants CRCs. Replays compiled PSOs without dispatching the kernels. [Pinned DXIL, SPIR-V, root signature and ISA digests](shader-identities.tsv) · [Untimed PSO compiler](pso_compile.cpp) · [Driver statistics](stats)

The compiled Radeon candidate has **64 explicit EXEC masks and 64 restores** in each kernel. It has zero ISA branch instructions. The DXIL's conditional blocks control which lanes are enabled for the residual calculation through the wave's EXEC mask on this driver. A wave with no matching lanes has no active lanes in that part of the code while still reaching the masked instruction sequence. This refines the source-level description of the boundary-only candidate. [Single-chain driver output](stats/dependent-candidate.txt) · [Four-accumulator driver output](stats/independent-candidate.txt)

RADV labels its static metric `Subgroups per SIMD` and reports 32 for all four. In this Mesa release the GFX10+ return value is scaled by `wave_size / 32`, so wave64 uses two units. A result of 32 yields the compiler-calculated limit of 16 wave64 waves per SIMD. Zero LDS and scratch refer to bytes per workgroup and per wave respectively. Dynamic hardware occupancy, resource use of title shaders, and title frame times remain unmeasured in this experiment. [Mesa 26.2.4 wave-unit calculation](https://github.com/chaotic-cx/mesa-mirror/blob/96cb43121031992b85767f9c1be8f3f48e22b1d2/src/amd/vulkan/radv_shader.c#L2938-L2980) · [Mesa statistic fields](https://github.com/chaotic-cx/mesa-mirror/blob/96cb43121031992b85767f9c1be8f3f48e22b1d2/src/amd/vulkan/radv_pipeline.c#L849-L862) · [AMD's occupancy guide](https://gpuopen.com/learn/occupancy-explained/)

## NVIDIA wave32 Vulkan replay

Fossilize captured the Vulkan pipeline create information from VKD3D-Proton for the same two wave32 synthetic kernels. Its native replay enabled `VK_KHR_pipeline_executable_properties` on the physical RTX 5060 Laptop GPU `10de:2d59` with NVIDIA 580.178.4. The four Vulkan archives contain exact shader modules, and the extracted SPIR-V bytes match both the same-process VKD3D dump and the prior NVIDIA diagnostic SPIR-V. Those byte matches select a unique compute PSO hash in each archive, which joins to the driver statistics. The replay compiles with the Vulkan capture-statistics flag. [Fossilize capture source](https://github.com/ValveSoftware/Fossilize/tree/556da9ff7d7616704dda515756219ab1dab693ec) · [Vulkan executable statistics](https://docs.vulkan.org/refpages/latest/refpages/source/vkGetPipelineExecutableStatisticsKHR.html) · [Pinned module and PSO identities](nvidia-identities.tsv)

| Synthetic wave32 kernel | Driver register count full → boundary | Driver binary size full → boundary |
| --- | ---: | ---: |
| One dependence chain | 25 → 21 | 50,688 → 62,976 |
| Four accumulators | 32 → 27 | 50,688 → 62,976 |

The driver's `Shared Memory Size` was 0 for all four native executables. The `Local Memory Size` field returned the same 68,719,476,736 across the four selected executables and the replay's internal pipelines. Per-executable scratch, spill counts, and dynamic occupancy remain unverified on NVIDIA. The capture and replay perform pipeline compilation. [Selected NVIDIA 580.178.4 statistics](nvidia-resources.tsv) · [Selected driver rows](stats/nvidia)

## Recheck with NVIDIA 620.73.4

On the same GPU with NVIDIA 620.73.4, the four DXIL files and their serialized root signature still matched the timing capture byte for byte. Each fresh VKD3D SPIR-V module had a different hash from its older counterpart. VKD3D reported a different set of device capabilities. The new captured archives each contained exactly one selected compute PSO whose module bytes matched that run's SPIR-V dump. This recheck measures driver resources for the newer translation and driver path. The timing experiment used the pinned 580.178.4 path. [New module and pipeline identities](nvidia-620.73.4-identities.tsv) · [Recheck fingerprints](stats/recheck-toolchain.tsv)

| Wave32 compiler path | Registers, dependence chain | Registers, four accumulators | Native executable bytes, both kernels |
| --- | ---: | ---: | ---: |
| Captured and replayed on 580.178.4 | 25 → 21 | 32 → 27 | 50,688 → 62,976 |
| Captured and replayed on 620.73.4 | 28 → 24 | 42 → 37 | 45,312 → 57,600 |
| Captured on 580.178.4, replayed on 620.73.4 | 28 → 24 | 42 → 37 | 45,440 → 57,728 |

The third row replays the original four Vulkan archives on the newer driver with the original compute pipeline hashes. The register reductions appear under both forms of SPIR-V on that driver. The Radeon recheck regenerated the original DXIL, SPIR-V, root signature and machine instruction words, with all recorded compiler statistics unchanged. [New capture selected statistics](nvidia-620.73.4-resources.tsv) · [Older archives on the newer driver](nvidia-580.178.4-on-620.73.4-resources.tsv)

## Reproduce on Radeon

Use a snapshot of the [earlier FP16 proof](https://github.com/cjt42554-crypto/larp/tree/d8da739793bf5e04686287aeabb1846e9b1a9c43/experiments/fp16-boundary-and-native/boundary). Build and emit the four timing DXIL containers as its README specifies. They are in the generated Radeon `base/timing` and `candidate/timing` directories. This replay uses a D3D12-capable Wine prefix and the hardware RADV ICD. Mesa's documented shader statistics and shader-dump options capture driver fields and assembly. The runner records the serialized root signature through VKD3D alongside the shaders. [Mesa RADV_DEBUG options](https://docs.mesa3d.org/envvars.html#envvar-RADV_DEBUG)

```sh
sha256sum -c SHA256SUMS
python3 -B verify.py | diff -u native-resources.tsv -

mkdir -p build
x86_64-w64-mingw32-g++ -std=c++20 -O2 -static pso_compile.cpp \
  -o build/larp_shader-cad1ec3a4675d981.exe -ld3d12 -ldxgi -ldxguid -luuid

export STATS_WINE=/path/to/selected/wine
export STATS_PREFIX=/path/to/prepared/d3d12-prefix
export STATS_RADV_ICD=/path/to/radeon_icd.json
bash replay-radv.sh build/larp_shader-cad1ec3a4675d981.exe /path/to/emit/radeon replay
python3 -B verify.py --capture replay --out replay-stats > replay-resources.tsv
```

The example executable name matches the earlier synthetic test's process name for runtime application-profile selection. The Python tool checks DXIL, SPIR-V, root bytes, wave size and native instruction words before reporting shader resources. Pass `--historical /path/to/original/diagnostic/log.txt` to compare the two complete driver assembly streams. For a different GPU driver record its results as a separate data point. [Driver and implementation fingerprints](stats/toolchain.tsv)

## Reproduce on NVIDIA

Build Fossilize at `556da9ff7d7616704dda515756219ab1dab693ec` with its Git submodules. Apply the included zero-context patch in that checkout. It adds a switch to export compute module bytes from the archive. The capture script selects the built layer for the four synthetic processes only. [Pinned Fossilize source](https://github.com/ValveSoftware/Fossilize/tree/556da9ff7d7616704dda515756219ab1dab693ec)

```sh
fossilize_source=/path/to/fossilize-checkout
fossilize_build=/path/to/fossilize-build
git -C "$fossilize_source" apply --unidiff-zero "$PWD/fossilize-compute-spirv.patch"
cmake -S "$fossilize_source" -B "$fossilize_build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DFOSSILIZE_REPLAYER_SPIRV_VAL=OFF -DFOSSILIZE_TESTS=OFF
cmake --build "$fossilize_build" --target VkLayer_fossilize fossilize-replay fossilize-disasm

export STATS_NV_ICD=/path/to/nvidia_icd.json
bash replay-nvidia.sh build/larp_shader-cad1ec3a4675d981.exe /path/to/emit/nvidia "$fossilize_build" nv-replay
python3 -B verify-nvidia.py --capture nv-replay --out nv-replay-stats > nv-replay-resources.tsv
python3 -B verify-nvidia.py | diff -u nvidia-resources.tsv -
```

The default verifier selects the 580.178.4 identity and results. For a capture on 620.73.4, use `--driver 620.73.4` and compare the result with `nvidia-620.73.4-resources.tsv`. To reproduce the crossover, keep the four locally generated 580.178.4 archives and their capture and extraction logs. On 620.73.4, run the commands below using those archives. The verifier checks the earlier raw archive module and the same pipeline hash in the newer replay.

```sh
old_capture=/absolute/path/to/the/580.178.4/nv-replay
replay="$PWD/nv-replay-580-on-620"
export VK_DRIVER_FILES="$STATS_NV_ICD"
for role in dependent-base dependent-candidate independent-base independent-candidate; do
    mkdir -p "$replay/$role"
    (
        cd "$replay/$role"
        "$fossilize_build/cli/fossilize-replay" --enable-pipeline-stats pipeline-stats.csv --num-threads 1 \
            "$old_capture/$role/"*.foz > replay.log 2>&1
    )
done
python3 -B verify-nvidia.py --capture "$old_capture" --replay-driver 620.73.4 \
    --replay "$replay" --out nv-crossover-stats | diff -u nvidia-580.178.4-on-620.73.4-resources.tsv -
```
