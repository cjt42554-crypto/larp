# GPU timing for RayQuery literal-zero commit `27924a2d`

## Method

| Variant | Source commit |
| --- | --- |
| A | `1243a7b09f00129114726d15fea8db49b944b666` |
| B | `f67d7abc7577e1c7e7173f492679d9a6425c480f` |
| D | `27924a2d03a8529622f995598954a7817b0a4aec` |

Each scratch source build invokes the production `emit_ray_valid` and
uses a separate Cargo target. One synthetic compute dispatch evaluates
16 runtime-varying finite ranges per lane in 2,048 groups of 128 lanes,
with either literal `+0` TMin or dynamically clamped TMin. All 262,144
lane outputs in all three variants matched the CPU reference for each
case. GPU `EndQuery` timestamps surround each dispatch. Two sessions of
48 measured rounds use all six execution orders equally within one
command list per session and case. Twelve rounds per session warm up the
pipelines. Each measured slot contains guard, synthetic input and
writeback work. The benchmark scope excludes `TraceRayInline`, scene
traversal and game frame time.

GE-Proton11-16 uses DXVK `a541938e36e0587` and VKD3D-Proton
`020fc9441762f67+`. NVIDIA `10de:2d59`, driver 580.178.04, exposes wave32.
RADV `1002:13c0`, Mesa 26.2.4, exposes wave32 and wave64. The explicit
requested wave appears in each shader's DXIL metadata. The D constant
path contains two endpoint comparisons and one OR per evaluation in
both DXIL and VKD3D-Proton SPIR-V. D's literal and production-shaped
integer-bitcast zero produce identical DXIL disassembly.

## Measured dispatch times

Medians and p95 values are pooled from the 96 rounds per row, in
microseconds per dispatch. D/B is the median within-round change, with
the interquartile range in brackets.

| GPU configuration | Guard | Median µs A → B → D | p95 µs A → B → D | Paired D/B |
| --- | --- | ---: | ---: | ---: |
| RTX 5060 Laptop wave32 | Constant +0 | 7.968 → 7.968 → 7.968 | 8.032 → 8.072 → 8.064 | 0.00% [−0.40%, +0.40%] |
| RTX 5060 Laptop wave32 | Dynamic | 10.016 → 12.064 → 12.064 | 12.032 → 12.072 → 12.136 | 0.00% [−1.14%, +0.27%] |
| RADV wave32 | Constant +0 | 114.040 → 156.760 → 140.400 | 120.530 → 157.100 → 141.200 | −10.44% [−10.48%, −10.39%] |
| RADV wave32 | Dynamic | 196.120 → 228.040 → 228.040 | 196.560 → 228.600 → 228.600 | 0.00% [−0.02%, +0.02%] |
| RADV wave64 | Constant +0 | 95.320 → 127.200 → 111.320 | 95.530 → 127.420 → 111.700 | −12.48% [−12.51%, −12.46%] |
| RADV wave64 | Dynamic | 196.120 → 231.720 → 231.720 | 196.560 → 232.280 → 232.280 | 0.00% [−0.02%, +0.02%] |

D reduces the initial fix's constant-path time on RADV, with a
remaining paired increase relative to A of 23.11% on wave32 and 16.79%
on wave64 in this guard-only workload.

The source stamps and both timestamp sessions are in
[`NVIDIA abd-1`](results/nvidia/abd-1/), [`NVIDIA abd-2`](results/nvidia/abd-2/),
[`RADV abd-1`](results/radeon/abd-1/) and [`RADV abd-2`](results/radeon/abd-2/).
The generic timestamp recorder calls its third slot `C` and names its
column `optimized_ticks`. In these four directories that slot is
always D, as recorded in `input-shaders.sha256`. The computed
statistics are in [`timing-abd.txt`](timing-abd.txt).
