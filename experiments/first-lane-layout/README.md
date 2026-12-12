# First-lane reads in straight-line compute shaders

**A varying first-lane read can return the wrong value in half of a wave even when no other instruction asks for a wave layout.** The smallest test broadcasts `13 + thread_id` in a 64-thread group. On the RTX, thread 32 used to get 45 instead of 13 in both debug and release. Both corrected builds returned 13 across the group on both adapters.

[Candidate source and tests](https://github.com/cjt42554-crypto/larp/commit/56dedf046d5372bb1911cf4eef22abb354254fd0) · [Parent](https://github.com/cjt42554-crypto/larp/commit/06e8798f3e9c76b8ba8e75fde53cc263900c2fde) · [Patch](fix.patch) · [Reproduction](reproduce.md) · [Translation costs](translation.md)

## What changes

The earlier [numeric select fix](https://github.com/cjt42554-crypto/larp/tree/e2cad5254846d711432992c3775fcb0018c728c1/experiments/numeric-select-readback) handled a separate reason to use console lane order. Here a single `v_readfirstlane_b32` can be sufficient. For each eligible vector input the emitter looks up its reaching value. If the existing analysis cannot show the value is the same across lanes, both the layout and the split-wave decisions now take that read into account. The code computes the control-flow check on demand, caches it and reuses the uniformity analysis for the exchange.

The additional path requires a single terminating compute block with no predecessors, complete guest waves, no EXEC guards, no guest shared memory or explicit group barrier, and no descriptor waterfall. It excludes the paired and wave-local modes. These restrictions let the whole group reach the new synchronization points together. Other reasons for requesting a wave layout still work independently. A uniform scalar copy left the bytecode and group dimensions unchanged in every multidimensional control.

## Two independent reproductions

**1. Small regression on the numeric fix.** [Library receipts](results/wave-builds.tsv) track the parent with tests only and with the implementation added. On Linux the [metadata check](results/linux-test.tsv) first observed an unrestricted `0..4294967295` in place of `32..32` and then passed for both configured widths. The [native test suite](results/linux.tsv) finished with 257 passes, zero failures and six ignored. The opt-in hardware test has a separate [eight-run record](results/gpu-test.tsv). The Radeon returned the desired value even before the fix in this one-dimensional example.

| Windows GNU under Wine, debug library | Numeric parent, pass / fail / ignored | Candidate, pass / fail / ignored |
| --- | ---: | ---: |
| NVIDIA | 289 / 1 / 7 | 290 / 1 / 7 |
| Radeon | 286 / 4 / 7 | 287 / 4 / 7 |

All [297 existing outcomes](results/windows.tsv) per card matched the [previous clean run](results/baseline.tsv) with the same parent sources. The new metadata test passed. The existing opt-in remained ignored by default, so the table excludes the separate hardware invocations. The quotient check failed on both cards. The MBCNT, legacy zero and texel-edge checks also failed on Radeon. This branch contains none of those separate changes.

**2. Multidimensional readback.** Six separate instrumented builds use the [upstream snapshot](https://github.com/larpcity/larp/commit/aad142541251e01b348beb1e5ea20ed6cae6f83e). Its change since the numeric fix's upstream parent was confined to `texevents.rs`. [Build hashes](results/builds.tsv) connect the numeric and bounded lowerings to the parent and candidate. The [generated programs](dimension.py) run once per group with `8×8×1`, `16×8×1` or `4×8×4` threads. Each thread writes its own word. For flat index `f = x + X*y + X*Y*z` and guest width `w`, the varying oracle is `seed + 256 * (f - f % w) + f`. The uniform oracle is `seed + f`. Two seeds, three repeats and both adapters contribute to every build.

| Build | Readbacks with any error / total | Wrong words / total |
| --- | ---: | ---: |
| Upstream release | 54 / 216 | 2,880 / 23,040 |
| Numeric fix release | 54 / 216 | 2,880 / 23,040 |
| Prototype debug | 0 / 216 | 0 / 23,040 |
| Prototype release | 0 / 216 | 0 / 23,040 |
| Bounded debug | 0 / 216 | 0 / 23,040 |
| Bounded release | 0 / 216 | 0 / 23,040 |

The [word stream](results/reads.tsv) contains all 138,240 words in thread order, eight hex digits per word. On each baseline NVIDIA had 960 errors in `6432` and Radeon had 1,920 across `3232` and `3264`. Exactly indices 32–63 in each 64-thread span failed in those varying cases. The unrestricted results follow a grouping of 32 on NVIDIA and 64 on Radeon here. The first two digits identify guest width and the last two identify the translator's host profile. The profile alone gives no physical subgroup measurement.

The [648 container records](results/programs.tsv) represent 15 distinct DXIL digests. Every captured container passed DXV. The varying candidate used `min(guest, profile)` and a flattened host group while restoring the original guest coordinates. The earlier prototype and bounded implementation emitted the same containers throughout. The optimized uniform arm alone includes 54 matching controls. The [offline checker](geometry_check.py) independently rebuilds the expected outputs from XYZ coordinates and verifies the exact error positions, dimensions, width bounds, sizes and digest relationships.

## Limits and costs

- A varying read whose scalar result is unused can still trigger the new layout. On the split path an entry allocator and shared-memory synchronization may survive dead-code elimination. This is a source-review finding. Its occurrence and run time in real workloads are unknown.
- The separate [timing experiment](translation.md) measures CPU translation. In its 64-read split stress case the corrected path took 40.9% longer than the numeric parent without the added exchanges. The repeated test of eligibility was removed from the prototype. That cut translation time by 21.8% for a split case with just the final read varying.
- The fixed-pin readback uses direct thread-dependent and scalar sources. The earlier comparison-mask chain was tested with the previous prototype. This series gives no fresh hardware result for that chain, dead reads, divergent or partial waves, devices restricted to 64 lanes, or multiple exchanges in a single dispatch.
- Physical adapters were an AMD integrated Radeon (`1002:13c0`, RADV 26.2.4) and an RTX 5060 Laptop (`10de:2d59`, driver 620.73.4). Runs used GE-Proton11-16, VKD3D-Proton and Xvfb. These results cover synthetic shaders, with no native Windows, WARP, title rendering or frame-time measurement.

AI-assisted. Cache: FULL for the implementation. This evidence tree adds only synthetic test material and measurements.
