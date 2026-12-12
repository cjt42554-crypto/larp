# A separate wave-width check for v_mbcnt

[PR 6012](https://github.com/larpcity/larp/pull/6012) removes a shared-store race from a hardware test. Both live cases in the PR request wave32. The [prior wave32 readback](https://github.com/cjt42554-crypto/larp/tree/34ed72d5541d3e82df480efa2b0027a7e8ea2fa5/experiments/mbcnt-wave32-6012) explained the adapter-dependent result. This extension checks both the hardware-reported width and the guest lane numbering when 64 guest threads run on either width.

All source and tests refer to the clean trial merge of `8136ef6b1adf23cf537dabd5a98597bd9e67b89a` into `6bf24d1fb2da9621ddd9af4710727e5f2d2781ae`. The resulting Git tree is `d57c76ce6e08fbc3d64d3d7b77612bb662e0c0d0`. The only difference from that main is `crates/larp-shader/src/emit/buffer_tests.rs`, +12/−3. The optional [readback test](mbcnt-width-readback.patch) also changes only that test file. Cache: NONE.

## Results

The synthetic test dispatches a 64-thread group. A direct DXIL control records the host [wave lane count](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/wavegetlanecount) and [lane indices](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/wavegetlaneindex). The translated guest fixture separately checks the requested [compute shader wave size](https://microsoft.github.io/DirectX-Specs/d3d/HLSL_SM_6_6_WaveSize.html) in PSV0 and reads a distinct four-word result per thread. It uses two runtime inputs, 3 and 19. [Expected results and source locations](WIDTH.md)

| Adapter | Host width read by the control | Guest width | Good records per process | Expected mismatches after moving the input |
| --- | ---: | ---: | ---: | ---: |
| AMD RADV | 32 | 32 | 128/128 | 0 |
| AMD RADV | 32 | 64 | 128/128 | 40 |
| AMD RADV | 64 | 64 | 128/128 | 40 |
| NVIDIA | 32 | 32 | 128/128 | 0 |
| NVIDIA | 32 | 64 | 128/128 | 40 |

Three separate processes per adapter and input variant agreed on every row. The direct 32-wide controls returned each lane index 0–31 twice. The Radeon 64-wide control returned 0–63 once. The RTX adapter did not expose a 64-wide host. A 64-wide guest running across two 32-wide waves on the RTX is a different case.

The fourth output counts a bit in the low ballot from an upper guest lane. In a 64-lane guest, the count plus 11 changes from 11 to 12 at lane 36 or 52. [Changing only the root input](negative-input.patch) moves the selected thread to 35 or 51, clearing the low ballot. Keeping the original expectations then fails on 28 and 12 lanes respectively. The other three columns remain unchanged. Across all six negative processes, every one of the 360 mismatches occurred where predicted. The shader hashes were identical in each normal and negative pair. All five distinct final shader containers passed standalone Microsoft DXV. An earlier host-only diagnostic set an unused raw-buffer flag and failed DXV. The included fixture omits that flag and all final runs were repeated.

[Host counts and lane indices](evidence/host.tsv) · [Actual four-word readbacks](evidence/reads.tsv) · [Control status](evidence/runs.tsv) · [DXV receipts](evidence/dxv.tsv)

## Main and PR comparison

The original test alone failed three times on Radeon main with 36 instead of 5. It passed all three times on the trial merge, while both versions passed all three times on NVIDIA. A [separate check after the live assertions](trace-confirmation.patch) reported Lo 5 and Hi 7 on each GPU.

| Adapter | Main, passed / failed / ignored | Trial merge, passed / failed / ignored |
| --- | ---: | ---: |
| AMD | 280 / 4 / 6 | 281 / 3 / 6 |
| NVIDIA | 283 / 1 / 6 | 283 / 1 / 6 |

The complete shader-library runs have pre-existing failures. Both adapters fail the same FMA normalized-quotient assertion on both trees. AMD also fails the legacy multiply signed-zero and point-sample edge assertions on both trees. The only change in failure sets is removal of the AMD `mbcnt` failure. Some other tests report a skipped WARP path inside an otherwise passing test. These are Rust harness totals. [Suite records](evidence/suites.tsv) · [Build identities](evidence/builds.tsv)

The host used a Ryzen 9 9955HX with integrated AMD graphics (RADV 26.2.4, PCI 1002:13c0) and an RTX 5060 Laptop (NVIDIA 620.73.04, PCI 10de:2d59). Rust 1.100.1 targeted Windows GNU. Hardware tests used GE-Proton11-16 with VKD3D-Proton under Xvfb. Native Windows, WARP, graphics stages and gameplay were outside this study. Compare the [independent native AMD report](https://github.com/larpcity/larp/pull/6012#issuecomment-7647568020) for the PR test itself.

## Reproduce

Recheck all published numeric observations using `python3 -B check.py`. The checker regenerates the expected records by enumerating bits and verifies the exact affected lanes. [Replay instructions](REPLAY.md) describe the optional live runs. The package contains only source and numeric data. AI-assisted.
