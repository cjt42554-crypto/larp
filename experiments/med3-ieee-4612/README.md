# Larp #4612 · GFX10 IEEE MED3 verification

This evidence package characterizes the IEEE-on `V_MED3_F32` change from Larp baseline `9e67deae61b30935407fdf248085f8a98af71c78` to candidate `fa1f26aed04d583bda40569ad671839b5c8ba22e`. The original physical and timing measurements used the supplied patch on the same baseline. Independent builds of the exact candidate reproduced all 234 small-matrix candidate DXIL containers and all four timed candidate DXIL containers byte-for-byte. Native Windows WARP ran the exact candidate checkout directly. All workloads use synthetic operands and guest programs. [Upstream issue #4612](https://github.com/larpcity/larp/issues/4612) · [Exact candidate commit](https://github.com/cjt42554-crypto/larp/commit/fa1f26aed04d583bda40569ad671839b5c8ba22e)

| Experiment | Measured result | Evidence |
| --- | --- | --- |
| Physical guest wave32 | Explicit IEEE-on matches to native gfx1036 improved from 996 to 1,238/1,256 on AMD and from 932 to 1,246/1,256 on NVIDIA under both float masks. All 2,512 off/untouched outputs were identical in each configuration. | [Guest and native readbacks](physical/README.md) |
| Exact-commit DXIL | 234 candidate emissions identical to the frozen patch, across 13 guest shapes, three IEEE states, two guest widths, and three host settings. All passed DXV again. | [Separate clean replay](committed-emission/README.md) |
| Native Microsoft WARP | Explicit IEEE-on matches to the gfx1036 flush reference improved from 913 to 1,118/1,256. The 138 remaining differences were signed zero. All 2,512 off/untouched readbacks were identical. The native preserve-mode comparison is also included. | [Native Windows results](native-warp/README.md) · [Pinned source and replay](native-warp/REPRODUCE.md) |
| Warm CPU translation | 20 of 29 configurations produced byte-identical DXIL. Three-dynamic-operand IEEE-on median overhead was +1.91% to +4.40% across primary and repeat. A/A medians span −1.75% to +2.38%. | [Raw pairs, spread and validation](compile-cost/README.md) |
| GPU timestamps | The four explicit IEEE-on dispatch workloads in the main runs increased by +62.879% to +66.314% on Radeon and +77.108% to +77.419% on NVIDIA. Each uses 32 dynamic MED3 instructions per lane. | [Raw timestamps, readbacks and submitted DXIL signatures](gpu-timing/README.md) |

The physical accuracy matrix runs guest wave32 and separately emits guest wave64 for validation. The timestamp fixture runs guest wave64 on Radeon and guest wave32 on NVIDIA. WARP uses a four-lane host wave and guest wave32. Radeon physical accuracy uses the native FP32 denorm flush reference. NVIDIA physical accuracy uses the preserve reference. The WARP audit reports both. Runtime and compile timings apply to the listed workloads and host settings.

## Audit the saved results

From this directory with Python 3.10 or newer, run the offline audit. It checks the complete content manifest and the 13 decompressed readback fingerprints, regenerates the physical and WARP arithmetic counts, cross-checks the exact commit emissions and reconstructs the CPU and GPU timing statistics. It also reconstructs the 32 full GPU timing readback fingerprints from saved observed lane periods and the independent arithmetic model.

```sh
python3 -B audit.py
```

Each section includes separate replay steps for new execution or validation. The archived tables record DXIL and SPIR-V signatures, sizes and validation outcomes. The SHA-256 of the decoded original patch is `1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e`.
