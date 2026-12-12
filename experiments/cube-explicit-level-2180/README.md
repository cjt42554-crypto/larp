# Keep the explicit cube sample level

For a cube SRV showing physical mip levels 1 and 2, view-relative level 1 selects physical mip 2. [PR 2180](https://github.com/larpcity/larp/pull/2180) at `203963df` emitted a constant level zero on Wine. A small [explicit-level fix with two tests](https://github.com/cjt42554-crypto/larp/commit/9f8b81ba94abb5717e64b3cbbb6d67d8aaaa6802) restored the dynamic operand for `image_sample_l`. A separate [native-build guard](https://github.com/cjt42554-crypto/larp/commit/4ec7e53e56bbbde9dc5135fa744758bf92101d96) fixes a Linux linker failure on that head. These are two optional changes based on Corilyn's PR. The main tree tested here already preserves this explicit level.

## What we measured

Each legal test view has `MostDetailedMip=1`, `MipLevels=2` and `ResourceMinLODClamp=0`. An authored 4×4 R32_FLOAT cube has three physical mips. Every texel in a face and mip has the exact float value `16 × (physical mip + 1) + face`. The same translated program gets each new LOD through its fourth root constant. It uses a point sampler with a zero bias and an allowed range of 0–2. [Cube SRV specification](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ns-d3d12-d3d12_texcube_srv) · [SampleLevel reference](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/dx-graphics-hlsl-to-samplelevel)

| Source | LOD 0, +X / −X | LOD 1, +X / −X | Last operand of SampleLevel | DXIL size |
| --- | ---: | ---: | --- | ---: |
| Series parent `0a1635a7` | 32 / 33 | 48 / 49 | root word 3 | 3,008 B |
| Reviewed head `203963df` | 32 / 33 | 32 / 33 | literal 0 | 3,008 B |
| Head with explicit level preserved | 32 / 33 | 48 / 49 | root word 3 | 3,008 B |
| Main `6bf24d1f` | 32 / 33 | 48 / 49 | root word 3 | 2,812 B |

Every row held on both AMD RADV 26.2.4 and an RTX 5060 Laptop (NVIDIA 620.73.04), with both guest wave32 and guest wave64. These are one-thread compute dispatches with the guest flag varied. They do not require a physical 64-lane wave. Rust 1.100.1 targeted Windows GNU on Linux x86-64. The test used GE-Proton11-16 through Wine and Xvfb, with VKD3D-Proton on real hardware. Native Windows, a title, and reflection image quality were outside these tests.

All 16 captures passed standalone Microsoft DXV. The parent and repaired explicit-LOD containers were byte-identical for each adapter and guest setting. The original PR and parent also have equal byte lengths and the same operation name, despite different operands. The operand trace walks from the final float through a bitcast and element 3 of the first constant-buffer read. It observes the generated container handed to the test harness. [Readbacks](evidence/readback.tsv) · [Digests](evidence/shaders.tsv) · [Operand traces](evidence/operands.tsv)

## Two independent regressions

1. **Emitter.** A [test-only patch](level-contract.patch) uses the PR's existing synthetic cube helper. It compares the emitted explicit-level shader under both fallback settings, checks that it differs from the level-zero form, and confirms the level-zero shader stays unchanged. Both new checks fail on the old head and pass with [the correction](explicit-level.patch). In Windows GNU builds with no GPU required, the image test group went from 15 passes and two failures to 17 passes. [Combined fix and tests](explicit-level-and-tests.patch)
2. **Hardware.** The [opt-in test](head-cube-test.patch) reuses the existing D3D12 queue, pipeline, upload and readback harness. It compares sampled bits with the expected physical mip for two faces. Both guest cases failed on the reviewed head on both devices. Both passed on the parent, repaired head and the tested main. The [main version](tip-cube-test.patch) uses the newer test-view enum. The additional capture layers are optional.

There is a separate native Linux build issue. The unmodified parent passed 27 library tests, with four ignored. On the PR head, `cargo test --locked --no-default-features -p larp-shader --lib` failed to link `GetModuleHandleA` and `GetProcAddress`. The [platform guard](native-guard.patch) leaves the Windows function intact and returns false on other targets. That build passed 31 tests. Adding the two test cases gave 31 passes and two expected failures. With the level fix, 33 passed. Each completed Linux run had four ignored tests. Both patches and the optional GPU test together passed the 17 image checks under Wine and both hardware checks on both adapters. [Build identities](evidence/builds.tsv) · [Suite records](evidence/tests.tsv)

## Scope

The correction applies to explicit `image_sample_l` only. It retains `image_sample_lz` at zero. The PR's handling of biased, implicit and gradient sampling and its descriptor changes remain separate questions. The GPU fixture creates only valid views. [A separate source-level comparison](descriptor/README.md) models descriptor policies and checks valid range controls. It never submits invalid views to a device.

A trial merge against `044035b9` still conflicts in the descriptor host, shader cache, emitter module and lowering files. That main differs from the measured `6bf24d1f` only in the German locale. The production source changes here target the old PR tree. They add no flags or per-sample loads. Treat translator changes as Cache: FULL. The hardware readback overlays are test-only. [Reproduction](REPLAY.md) · [Prior single-mip controls](https://github.com/cjt42554-crypto/larp/tree/e278757daf4465a9a3fe9ff7cfef8e2f83371be7/experiments/cube-single-mip-2180)

AI-assisted.
