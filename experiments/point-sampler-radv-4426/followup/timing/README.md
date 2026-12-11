# Dynamic cost of the integer point-sampling correction

The experiment compares the current normalized point-coordinate bias with the integer texel-center candidate for [LarpCity #4426](https://github.com/larpcity/larp/pull/4426). Both variants emit DXIL from the same synthetic GFX10 guest instructions through `larp-shader` at `e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad`. The fixture enables the same hash-gated `rounded_points` lowering used for the listed programs. The candidate changes only `emit/lower.rs`. The generated root data, static sampler and view bindings match. DXV passed all eight containers. DXIL disassembly shows one or four `sampleLevel` calls per variant for the respective workloads.

Each dispatch samples a synthetic three-level `R32_FLOAT` texture. An explicit LOD of 1.25 selects mip 1 with point mip filtering. The selected dimensions are 80×48 and 96×56, based on the width of the listed 1280 and 1536 atlas textures reduced by four mip levels. Each invocation builds normalized coordinates `x * rcp(width)` and `y * rcp(height)` with `x = 1…64` and `y = 1…32`. The four-tap shader also samples the three neighboring texels and writes the minimum and maximum. Each invocation writes a disjoint UAV record. The texture encodes the mip and texel indices in exactly representable float values. For each variant and workload, an untimed dispatch after a sentinel reset reads back and checks every output word against the CPU oracle. Those checks cover 3,342,336 words per card per pass. They ran before timing and again in each of the timed-run passes.

For an axis of size `n`, the baseline adds `1 / (512 * n)` to the normalized coordinate `u`. The candidate has a guard at `|u| ≤ 10` and `1 ≤ n ≤ 16384`. Within it, the helper selects `floor(u * n + 1/512)` using integer operations on the original binary32 representation, then sends that texel's normalized center to the host sampler. The fallback applies the original bias. The benchmark exercises positive in-view coordinates in the candidate's guarded range where both variants select the same texels. It measures the cost of the guarded implementation with the common sampling work, including level selection and `getDimensions`. The fixture models the candidate's fixed-point rule in that domain. A hardware characterization of the console sampler and title-level frame times require separate experiments.

## Timing

The D3D12 DIRECT queue places timestamps immediately before and after each dispatch. The UAV barriers, resource copies and fence wait occur outside the timestamp intervals. Each of the eight workload combinations runs two passes of 16 warmup pairs and 64 recorded pairs. The order alternates AB/BA, and the second pass reverses the starting order. Each cell has 128 pairs equally split by order. Card totals are 1,024 recorded pairs. The analysis includes every recorded pair. The table reports the dispatch median for each variant and the median of the per-pair relative change `(B / A) - 1`. The [full summary](evidence/summary.tsv) also reports quartiles and medians by order and pass.

The device logs identify physical AMD Radeon Graphics `1002:13c0` with RADV 26.2.4 and NVIDIA GeForce RTX 5060 Laptop GPU `10de:2d59` with driver 620.73.4. The queue frequencies were 100 MHz and 1 GHz, respectively. The host runs Wine from GE-Proton11-16 with vkd3d-proton `020fc9441762f67+`. Each pair shares the same adapter, translated guest work, descriptor heap and output addresses. The tested texture region and queue are warm. These are dispatch-level results for the measured GPU stacks and coordinates.

| Device | Samples per lane | Threads per dispatch | Biased median, µs | Center median, µs | Median paired change |
| --- | ---: | ---: | ---: | ---: | ---: |
| Radeon | 1 | 16,384 | 3.480–3.520 | 7.800–7.840 | +124.00% to +125.58% |
| Radeon | 4 | 16,384 | 7.840–7.920 | 15.520–15.560 | +96.95% to +98.47% |
| Radeon | 1 | 262,144 | 48.080–48.180 | 118.860–119.160 | +147.22% to +147.30% |
| Radeon | 4 | 262,144 | 113.120 | 243.560–243.600 | +115.58% to +115.70% |
| RTX 5060 Laptop | 1 | 16,384 | 0.672 | 0.672–0.720 | 0.00% |
| RTX 5060 Laptop | 4 | 16,384 | 0.864–0.896 | 0.704–0.736 | −10.34% to −7.28% |
| RTX 5060 Laptop | 1 | 262,144 | 4.704–4.736 | 4.736 | 0.00% |
| RTX 5060 Laptop | 4 | 262,144 | 4.512–4.544 | 6.592–6.624 | +45.77% |

Ranges span the two texture shapes. Both small-dispatch NVIDIA four-tap distributions have a negative median and an interquartile range that crosses zero. The large NVIDIA four-tap distributions have Q1 of at least +44.64% and Q3 of at most +47.43%. The earlier independent NVIDIA run measured +45.07% to +45.42% in the same case and a neutral point-sampling median. The summary preserves each run separately. [Radeon raw ticks](evidence/radeon.tsv) · [NVIDIA raw ticks](evidence/nvidia.tsv) · [Earlier NVIDIA raw ticks](evidence/nvidia-first.tsv)

## Reproduce

From this directory, `bash verify.sh` checks the shipped files and recomputes the summary from the three raw captures. The analyzer verifies complete sample matrices, both starting orders, unique pair identifiers and positive timestamp deltas. [Validation and bindings](evidence/validation.tsv) · [Readback records](evidence/readback.txt)

To run the harness, set `LARP_REPO` to a clone that contains the pinned revision. The commands require Python 3.12 or later, Clang 21 with the AMDGPU assembler, Rust with the Windows GNU target, MinGW-w64, Wine, and DXC/DXV. The recorded run used Rust 1.100.1 and set `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER` to the MinGW GCC executable and `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS` to `-Clink-arg=-static -Clink-arg=-luuid`. The fixture uses synthetic resources.

```sh
python3 prepare.py "$LARP_REPO"
export MIP_RUST_TARGET=x86_64-pc-windows-gnu
export MIP_RUST_TOOLCHAIN=1.100.1
bash compile.sh biased
bash compile.sh center
capture_adapter() (
  export MIP_WINEPREFIX="$2" MIP_VULKAN_ICD="$3"
  bash run.sh emit "$1" && bash run.sh check "$1" && bash run.sh time "$1"
)
capture_adapter radeon "$RADEON_PREFIX" "$RADEON_ICD"
capture_adapter nvidia "$NVIDIA_PREFIX" "$NVIDIA_ICD"
python3 analyze.py Radeon=capture/radeon/pairs.tsv NVIDIA=capture/nvidia/pairs.tsv
```

`prepare.py` archives independent source snapshots, installs the Rust fixture and assembles the guest instructions. `compile.sh` builds each role in its own target directory. `run.sh emit` emits and validates both variants and compares their bindings. `run.sh check` validates readbacks without timestamp queries. `run.sh time` runs both timing passes and writes the paired tick differences. The programs assert the expected PCI identity and reject software adapters.

Use `MIP_WINEPREFIX` for a provisioned prefix with VKD3D-Proton D3D12 and DXGI libraries and `MIP_VULKAN_ICD` for the selected driver's Vulkan ICD JSON. `MIP_WINE`, `MIP_DXC` and `MIP_DXV` select executable paths when the defaults on `PATH` differ. `MIP_WINDOWS_DXIL` can point to the Windows validator DLL for the emitter. A repeated `time` invocation overwrites `capture/<gpu>/pairs.tsv` for that adapter. Copy the first file to another path to retain both runs. The `evidence` directory contains the recorded outputs.
