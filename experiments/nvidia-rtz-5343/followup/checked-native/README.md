# Checked native toward-zero conversion for #5343

The literal `legacyF32ToF16` lowering at #5343 head `039abdc2d9134c0ef3c8f2856c4d37572ffb4377` returned nearest-even results when the production opt-in was active on RTX 5060 Laptop / vkd3d-proton. The checked candidate restored the toward-zero bits on both guest instruction paths. Its two synthetic shaders are larger than the default integer versions. [Exact pull request](https://github.com/larpcity/larp/pull/5343)

## Numerical rule

For finite normal half values within range, the native narrowing chooses an encoding at one of the two adjacent half values. The helper masks off the half's sign, widens the magnitude with `legacyF16ToF32`, and compares the widened and original magnitude encodings as unsigned integers. Positive finite binary32 encodings have numerical order. The helper subtracts one from the half magnitude if the widened value is above the input. The result equals the lower magnitude for either neighboring choice, including fixed directed or nearest rounding policies. This argument assumes a correctly widened normal half and a native normal conversion that selects an adjacent encoding. [Direct3D type conversion instructions](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#TypeConversionInstructions)

Input magnitudes below the smallest normal half use integer arithmetic in units of `2^-24`. An input such as `0x33800000`, exactly one half subnormal, must yield `0x0001` even if the native path flushes it. The same integer case also protects against flushing the widened half. A binary32 subnormal or zero shifts entirely out, and the original sign bit is attached at the end. Finite inputs above 65,504 saturate, infinities remain infinities, and the helper reconstructs each original NaN's sign and top ten payload bits with the quiet bit set. [Checked helper](corrected-helper.rs)

The CPU test builds its reference from exact integer values of every finite half and uses binary search over the resulting binary32 boundaries. It checks each boundary and pairwise midpoint and their adjacent binary32 inputs with both signs. The corpus also includes additional deterministic finite patterns. The native models include six ways to choose the upper or lower magnitude and independent switches for narrowing and widening flush. In total, the test verified 18,705,888 numeric rounding and flush combinations and all 16,777,214 signed NaN payload patterns. [CPU reference](verify_numeric.cpp) [Recorded counts](evidence/numeric.txt)

## Physical D3D12 readback and DXIL size

The readback reuses the original #5343 witness's synthetic GFX10 bodies for `v_cvt_pkrtz_f16_f32`, `v_cvt_f16_f32` with `MODE.FP_ROUND=RTZ`, and the corresponding `MODE=RNE` control. The packed test compares both halfwords. The expanded inputs include adjacent representable values, even and odd ties, signed zeros, overflow, infinities, and NaNs with different signs and payloads. The fixture reads the real D3D12 adapter by LUID and initializes the actual `host_nvidia()` value. On NVIDIA `10de:2d59`, setting `LARP_F16_RTZ_NATIVE=1` activates the guard. Radeon `1002:13c0` retains the default integer path for both settings. [Guard observations](evidence/gates.tsv)

| RTX 5060 Laptop, production opt-in enabled | Unmodified head | Checked candidate |
|---|---:|---:|
| Packed RTZ | 108 / 268 mismatches | 0 / 268 mismatches |
| MODE=RTZ scalar | 108 / 268 mismatches | 0 / 268 mismatches |
| MODE=RNE scalar control | 0 / 268 mismatches | 0 / 268 mismatches |

For each original RTZ path, all 268 results equal the RNE oracle. For example, positive `0x3f803000` returns `0x3c02` before the correction and `0x3c01` after it. The subnormal midpoint `0x33c00000` changes from `0x0002` to `0x0001`, and finite `0x4788b800` changes from `0x7c00` to `0x7bff`. Both devices run GE-Proton11-16 with vkd3d-proton `020fc9441762f67+`. Their drivers are NVIDIA 620.73.04 and RADV 26.2.4. [Raw readbacks](evidence/readback/)

| Synthetic shader | Default integer instructions / bytes | Head native instructions / bytes | Checked native instructions / bytes |
|---|---:|---:|---:|
| Packed RTZ | 86 / 2,844 | 56 / 2,704 | 92 / 3,028 |
| MODE=RTZ scalar | 62 / 2,796 | 47 / 2,728 | 65 / 2,948 |

The instruction counts include the complete synthetic shader. The checked variant keeps one native narrowing and adds one widening per converted scalar. The gates and MODE=RNE controls preserve the original DXIL byte-for-byte. All variants pass DXV, and the physical runs use the same bytes captured during offline emission. The checked implementation is a reference for numerical behavior. Its static DXIL cost exceeds the default integer path in this fixture. Dispatch speed, frame time and native Windows drivers remain unmeasured here. [DXIL counts and SHA-256 values](evidence/containers.tsv)

## Verification and replay

`bash verify.sh` checks the source and capture hashes, independently recomputes all 6,432 physical output references from the input bits, checks the disassembled instruction counts, and reruns the C++20 boundary and NaN corpus. The source transformation replaces only the native helper and its opt-in documentation on the exact pull-request head. The patch applies to that exact head with `git apply --unidiff-zero`. Disassembly text omits trailing whitespace. [Patch](corrected-lowering.patch)

The build uses Python 3.12 or newer, Clang 21 with the AMDGPU assembler, MinGW-w64, Rust 1.100.1 with `x86_64-pc-windows-gnu`, Wine and DXC/DXV. Point `LARP_REPO` at a Git clone containing the pinned head. Set the Windows GNU cross-linker with `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER` and the tested linker flags with `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'`. `RTZ_PREFIX` selects a provisioned vkd3d-proton/DXVK Wine prefix. `RTZ_WINE`, `RTZ_DXC`, `RTZ_DXV`, and `RTZ_WINDOWS_DXIL` select binaries or the Windows validator DLL when their defaults differ. `RTZ_VULKAN_ICD` identifies the desired physical driver for a readback. The emit step disables the physical ICD.

```sh
bash verify.sh
python3 prepare.py "$LARP_REPO"
export MIP_RUST_TARGET=x86_64-pc-windows-gnu MIP_RUST_TOOLCHAIN=1.100.1
bash compile.sh head
bash compile.sh corrected
for variant in head corrected; do
    RTZ_PREFIX="$NVIDIA_PREFIX" bash run.sh nvidia "$variant" emit
    RTZ_PREFIX="$RADEON_PREFIX" bash run.sh radeon "$variant" emit
    RTZ_PREFIX="$NVIDIA_PREFIX" RTZ_VULKAN_ICD="$NVIDIA_ICD" bash run.sh nvidia "$variant" readback
    RTZ_PREFIX="$RADEON_PREFIX" RTZ_VULKAN_ICD="$RADEON_ICD" bash run.sh radeon "$variant" readback
done
PYTHONDONTWRITEBYTECODE=1 python3 verify_capture.py --physical
```
