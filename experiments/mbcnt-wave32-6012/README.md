# Wave32 `v_mbcnt` GPU readback

This opt-in test collects per-lane D3D12 readback evidence for the shared-output race in the existing `v_mbcnt` hardware test. The diagnostic adds one ignored Rust test and uses synthetic shader instructions. [Issue #5937](https://github.com/larpcity/larp/issues/5937), [PR #6012](https://github.com/larpcity/larp/pull/6012)

The shader dispatches one group of 32 threads. Each thread uses its workgroup index to write to its own dword. The test expects `v_mbcnt_lo(-1, 5)` to return `5` through `36` in lane order and `v_mbcnt_hi(-1, 7)` to return `7` in every lane. [AMD RDNA 2 instruction set, masked bit count](https://www.amd.com/content/dam/amd/en/documents/radeon-tech-docs/instruction-set-architectures/rdna2-shader-instruction-set-architecture.pdf#page=192)

## Run once

Use a Windows checkout of `larpcity/larp`, its pinned Rust toolchain, and a D3D12 adapter with Shader Model 6.6 and 32-lane waves. The same patch applies to `b4f5949d428947883898a41889495741b4473550` and `5a58cdce4cc0caf9c25b649778086c44e8be468c`. In PowerShell, run from the checkout root and set `$patch` to the path to the diagnostic patch.

```powershell
$patch = 'C:\path\to\mbcnt-wave32-readback.patch'
git apply --check $patch
if ($LASTEXITCODE) { throw 'The diagnostic patch does not apply' }
git apply $patch
if ($LASTEXITCODE) { throw 'Could not apply the diagnostic patch' }
cargo test --locked -p larp-shader --lib -- --ignored --exact emit::buffer_tests::gpu::mbcnt_wave32_readback_matches_each_lane --nocapture
```

A successful hardware run prints `mbcnt readback matched all 32 lanes for both operations` and `test result: ok. 1 passed`. A `skipping mbcnt GPU readback` message means no hardware result was collected.

## Same-address control

With the diagnostic patch applied, apply `mbcnt-same-address-control.patch` and run the same command. The control clears the buffer store's `offen` bit so all threads write to dword zero. The `v_mbcnt_lo(-1, 5)` readback assertion should fail. Reverse the control with `git apply -R` before re-running the positive test.

## Hardware observations

The baseline was `5a58cdce4cc0caf9c25b649778086c44e8be468c`. [PR #6012](https://github.com/larpcity/larp/pull/6012) at `8136ef6b1adf23cf537dabd5a98597bd9e67b89a` merged on top without conflicts, producing tree `c6deb02fa32fd09f4030908ea8aa877178794449`. The two diagnostic variants use independent copies of the baseline. The proposed upstream single-thread change and the optional 32-lane diagnostic can be evaluated separately.

| Hardware test | AMD 1002:13c0 | NVIDIA 10de:2d59 |
| --- | --- | --- |
| Original A7 test | 3/3 failed with 36 instead of 5 | 3/3 passed |
| #6012 on the same main | 3/3 passed | 3/3 passed |
| One additional run with markers after the assertions | Lo 5, Hi 7 | Lo 5, Hi 7 |
| Separate words per lane | 3/3 matched 5 through 36, then 32 sevens | 3/3 matched 5 through 36, then 32 sevens |
| Same-address control | 3/3 failed, first word 36 | 3/3 failed, first word 5 |

All 31 remaining words in the control were zero on both adapters. The test fails at the Lo vector comparison, so the Hi vector is left unreported in that case. The first word alone could look correct on NVIDIA in this control. The observed winner is specific to these runs. No portable store ordering is assumed.

[Observations](observations.tsv) are limited to synthetic assertions. A dash means no value was captured. The standalone 32-lane observation assumes local thread order matches lane order on these devices. The [extra markers](trace-confirmation.patch) are applied to the trial merge separately to verify the hardware branch executed. This is useful because a device initialization error can return before the original live assertions. The existing test name is `emit::buffer_tests::gpu::a7_mbcnt_all_ones_fast_path_eliminates_countbits`.

Rust 1.100.1, x86_64-pc-windows-gnu, GE-Proton11-16, VKD3D-Proton, private Xvfb, AMD RADV 26.2.4 and RTX 5060 Laptop 620.73.04. This test does not depend on a game or on WARP. Native Windows was outside this run.

AI-assisted.
