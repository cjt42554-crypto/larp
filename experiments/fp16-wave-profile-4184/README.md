# FP16 FMA rounding-boundary profiling

This standalone D3D12 compute fixture verifies a wave counter for the conditional TwoSum candidate in #4184. A host wave that reaches a fused operation contributes one record per decision site and dynamic visit. The record stores the observed host width, the number of active lanes, and how many of those lanes satisfy the actual residual branch predicate. Both halves of a packed operation have independent sites. The fixture uses authored synthetic half operands. [Issue request](https://github.com/larpcity/larp/issues/4184#issuecomment-7552372329) · [Boundary predicate used by the candidate](https://github.com/cjt42554-crypto/larp/tree/d8da739793bf5e04686287aeabb1846e9b1a9c43/experiments/fp16-boundary-and-native/boundary)

## Available title measurements

The public RTX 2060 test compared main `1243a7b09f00129114726d15fea8db49b944b666` with the full TwoSum correction from #4489 `11f4b76bfd87e1c6b56855521bc1007c8aa5037b` on the same base. It used separate warm caches, Windows 11 build 26200 and driver 610.88, a Series S profile, 1920×1080 output with 640×368 rendering, and one load per build. Each load started at the same save with 90 seconds hands off and about two minutes of similar actions. The usable timing series had 54 baseline and 51 candidate reporting buckets of approximately five seconds. The views differed. [Public report](https://github.com/larpcity/larp/pull/4489#issuecomment-7551069930) · [Author's follow-up](https://github.com/larpcity/larp/pull/4489#issuecomment-7551188263)

| Face-rig program | Baseline mean ms per reported stretch | Full TwoSum mean ms per reported stretch | Baseline stretches per frame |
| --- | ---: | ---: | ---: |
| `f8425d3c03df62a0` | 0.398 | 0.442 | 6.35 |
| `e4576c6eca0f8ce3` | 0.101 | 0.111 | 9.33 |
| `0709e8356abd9082` | 0.099 | 0.110 | 9.33 |
| `b22a16a178976e1b` | 0.022 | 0.024 | 14.83 |

Multiplying each reported time by its baseline frequency gives about **4.72 → 5.22 ms per frame** across these four GPU timestamp zones, an increase of **0.505 ms** from the published rounded values. The source coalesces consecutive uses of the same pipeline in the same phase, and a stretch runs until the next mark. Adjacent work and queue overlap can affect those times. The public rows establish a four-program estimate for full TwoSum on one wave32 device. For the boundary-only variant, actual hit rates, allocated registers, measured occupancy, and interleaved frame times in the title still need measurements. #3825's title results cover the narrower f32-to-f16 conversion independently. [Pipeline mark](https://github.com/larpcity/larp/blob/1243a7b09f00129114726d15fea8db49b944b666/crates/larp-gpu/src/draw.rs#L3258-L3263) · [Mark coalescing](https://github.com/larpcity/larp/blob/1243a7b09f00129114726d15fea8db49b944b666/crates/larp-gpu/src/cardzones.rs#L282-L293) · [Zone boundaries](https://github.com/larpcity/larp/blob/1243a7b09f00129114726d15fea8db49b944b666/crates/larp-gpu/src/cardzones.rs#L66-L81) · [#3825](https://github.com/larpcity/larp/pull/3825)

## Synthetic physical validation

Microsoft DXV validated the wave32 and wave64 shader-model 6.6 containers. On D3D12 through GE-Proton11-16 and VKD3D-Proton `020fc9441762f67+`, each configuration ran 59 dispatch windows, including eight zero-activity windows, an exactly-full window, a deliberately undersized window and a window one entry short. All 3,040 wave/site counts from the complete windows matched the independent CPU expectation. The final replay also checked that the bytes beyond the last record stayed zero. The initial separate wave64 run timed out during Radeon device creation. Its isolated-prefix retry and the final guarded replays succeeded. [Raw readbacks and toolchain](results)

| Physical adapter and requested width | Complete wave/site visits | Expected overflow tests |
| --- | ---: | ---: |
| Radeon `1002:13c0`, RADV 26.2.4, wave32 | 1,216 | 2 |
| Radeon `1002:13c0`, RADV 26.2.4, wave64 | 608 | 2 |
| GeForce RTX 5060 Laptop `10de:2d59`, 580.178.4, wave32 | 1,216 | 2 |

The fixture verifies zero hits, one hit, all hits, partially active waves, waves with lane 0 inactive, and distinct packed-half counts in both RNE and RTZ. The collision cases exercise independent wave leaders appending concurrently. With the deliberately sparse branch, the wave32 sites each saw 5 active lanes and 3 or 2 hits. Wave64 saw 9 active lanes and 5 or 4 hits. In the one-hit wave32 case, every wave enters the residual branch while only 1 in 32 active lanes requires it. The branch predicate can also be true at an exact midpoint whose residual is zero. Counters describe the decision to run TwoSum, which is the event that affects branch cost. [Counter](capture_wave.hlsli) · [Fixture](probe.hlsl) · [Independent audit](verify.py) · [HLSL active-lane count](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/waveactivecountbits)

## Local collection protocol

1. **Match the builds and workload.** Make A the always-correct full TwoSum implementation and B the boundary-only implementation on the same source base. Record both build SHAs, driver/runtime, device ID, graphics options, guest profile and route. Use separate warmed shader and pipeline caches and the same repeatable sequence of views and actions. Start with the four reported face-rig programs and a separately labeled world route. Take several A→B and B→A pairs per adapter, with warm-up and measured interval chosen before capture. Compare wave32 and wave64 only where the uninstrumented backend supports those widths. A guest wave64 can execute as two host wave32 waves. [Larp contributor rules](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/AGENTS.md) · [Earlier synthetic timing and trade-offs](https://github.com/cjt42554-crypto/larp/tree/d8da739793bf5e04686287aeabb1846e9b1a9c43/experiments/fp16-boundary-and-native/boundary)
2. **Measure predicate frequencies in a temporary diagnostic build.** The insertion point is the candidate's existing `needs_residual` predicate in `Lower::fused_half_sum`, before the branch. Keep it in the same host control-flow region. Pass the actual branch condition, which can differ from a guest EXEC mask if the compiler widens work. Allocate a diagnostic raw UAV through the owning Larp pipeline, with a writable buffer separate from the title's resources. The fixture shows how its root signature binds a dedicated UAV. Keep a host mapping from the recorded site ID to program hash, stage, instruction offset, opcode, packed half, guest width and rounding mode. Tag each sampled batch with scene, frames, and adapter. Preserve the candidate's target host wave width. For graphics variants, first verify stage support and pixel helper-lane semantics, which differ from compute. The supplied GPU test covers compute. [Current root-signature construction](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-gpu/src/pipeline/host.rs#L1356-L1380) · [Pixel helper-lane rules](https://microsoft.github.io/DirectX-Specs/d3d/HLSL_SM_6_7_Wave_Ops_Include_Helper_Lanes.html)
3. **Read back complete windows.** Give a selected command batch its own capture slice, zero its header before the UAV is writable, and mark which queue owns each slice. Reserve room for `8 + 16 × capacity` bytes using the allocation size as the bound. Copy to readback after a UAV-to-copy transition, collect after the owning queue's fence, and recycle after that fence. Slice batches to stay within capacity. The saturating counter records overflow instead of wrapping or writing beyond capacity. Recapture saturated measured windows with larger slices or more sampling boundaries. With simultaneous queues, use distinct slices or wait for all writers before a shared copy. Keep only numerical aggregates with the site map and capture metadata for sharing. [Fixture host barriers and bounds](readback.cpp) · [Counter layout](capture_wave.hlsli)
4. **Record frame times and native occupancy in separate uninstrumented runs.** Predicate counting adds collectives, per-wave atomics and stores that can change register allocation and timing. A/B timing uses uninstrumented binaries throughout. For application cadence on Windows use PresentMon on one process and swapchain with consistent frame generation, resolution and pacing settings. Match route segments and capture length. Use `LARP_CARD_TIMES` for per-program queue-zone attribution in both builds with the same flags. Treat its five-second zone averages, interval maxima and missing-mark counts as separate from application frame samples. `LARP_GPU_TIMING` changes submission scheduling. [PresentMon metrics](https://github.com/GameTechDev/PresentMon/blob/main/README-ConsoleApplication.md#csv-columns) · [Larp queue zones](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-gpu/src/cardzones.rs#L940-L1047) · [Larp timing settings](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/docs/environment-variables.md#L140-L143)
5. **Associate native resources with exact PSOs.** Record tool version, actual native width, program/PSO identity, and shader stage. On AMD, RGP can provide allocated VGPRs, LDS and theoretical occupancy for the selected pipeline, and sampled occupancy in its wavefront view. On NVIDIA, Nsight Graphics Shader Profiler reports registers per thread for a selected shader, and suitable runtime captures can report occupancy. PIX counter availability depends on the device and driver. On Vulkan, executable statistics require the actual underlying pipeline's capture flag and enabled feature, with driver-defined metric names. Record unavailable metrics explicitly. DXIL temporary counts, SPIR-V IDs, and the fraction of active lanes reaching the boundary measure different things from native register allocation and hardware occupancy. [AMD occupancy](https://gpuopen.com/learn/occupancy-explained/) · [NVIDIA Shader Profiler](https://docs.nvidia.com/nsight-graphics/UserGuide/shader-profiler.html) · [PIX hardware counters](https://learn.microsoft.com/en-us/windows/pix/gpu-captures/hardware-counters) · [Vulkan executable statistics](https://docs.vulkan.org/refpages/latest/refpages/source/vkGetPipelineExecutableStatisticsKHR.html)

For Windows present intervals, use the same PresentMon binary and layout on each run. One command using the legacy metric on a current console build looks like this.

```powershell
PresentMon.exe --process_id 1234 --timed 60 --terminate_after_timed --v1_metrics --output_file 01-A.csv
```

List the CSV files in capture order in a tab-separated manifest. Take separate manifests per scene and adapter. The analyzer rejects mixed process/swapchain rows in a window. It reports sample counts, nearest-rank p50/p95/p99, within-pair differences and medians of those differences across runs. It accepts `MsBetweenPresents`, PresentMon 2.3's `FrameTime`, and newer `MsBetweenAppStart`. Use one exact column consistently across both builds. Positive time deltas mean B took longer. [PresentMon options and timing definitions](https://github.com/GameTechDev/PresentMon/blob/main/README-ConsoleApplication.md#command-line-options) · [PresentMon 2.3 column names](https://github.com/GameTechDev/PresentMon/blob/v2.3.0/README-ConsoleApplication.md#csv-columns)

```tsv
pair	variant	csv
01	A	01-A.csv
01	B	01-B.csv
02	B	02-B.csv
02	A	02-A.csv
```

```sh
python3 -B summarize.py frames paired-runs.tsv --metric MsBetweenPresents
```

## Reproduce

Use Python 3.10 or newer, DXC and DXV, and a C++20 toolchain with D3D12 and DXGI headers. Use an accessible adapter that supports the requested Shader Model 6.6 wave size. The archived data are plain text. Execute these commands from the package root.

```sh
sha256sum -c SHA256SUMS
python3 -B verify.py results/radeon32 results/radeon64 results/nvidia32
python3 -B summarize.py waves results/radeon64/windows.tsv results/radeon64/records.tsv --omit-overflow
bash build-dxil.sh build
x86_64-w64-mingw32-g++ -std=c++20 -O2 -static readback.cpp -o build/wave-readback.exe -ld3d12 -ldxgi -ldxguid -luuid
# Use a prepared Wine prefix with VKD3D-Proton and an ICD for the selected adapter.
wine build/wave-readback.exe build/probe-64.dxil 64 1002 13c0 windows.tsv records.tsv
```

On Windows, compile in an MSVC developer prompt with the Windows SDK and run directly.

```powershell
cl /std:c++20 /EHsc /O2 readback.cpp /Fe:build\wave-readback.exe d3d12.lib dxgi.lib dxguid.lib
build\wave-readback.exe build\probe-32.dxil 32 10de 2d59 windows.tsv records.tsv
```

The `--omit-overflow` switch in the archived replay excludes the expected synthetic overflow controls and lists them in the result. The normal analysis rejects saturated captures. The two TSVs are keyed by `window`. In `records.tsv`, `boundary_lanes` counts lanes taking the residual branch, and the same `site` can contribute many dynamic wave visits. A zero-hit wave has a valid row. A zero-activity window has a valid header with zero rows. The analyzer streams records into histograms by site and actual host width.
