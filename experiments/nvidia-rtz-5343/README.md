# NVIDIA Vulkan RTZ readback on LarpCity #5343

On the exact PR head `039abdc2d9134c0ef3c8f2856c4d37572ffb4377`, `LARP_F16_RTZ_NATIVE=1` produced round-to-nearest-even values for two toward-zero guest paths on RTX 5060 Laptop `10de:2d59`, driver 620.73.04, under Wine/VKD3D-Proton `020fc9441762f67+` from GE-Proton11-16. With the variable unset, both paths produced the required toward-zero values for all inputs. The AMD Radeon `1002:13c0` on RADV 26.2.4 produced toward-zero values for both paths with both environment settings. The variable remained inactive on AMD. [Exact PR](https://github.com/larpcity/larp/pull/5343) · [Device and flag records](data/identity.tsv)

The fixture builds the real emitter from the exact tree and adds three synthetic GFX10 bodies. It configures `host_nvidia()` from the vendor of the actual device LUID in the same way as `larp-gpu`, then runs the actual environment switch in one process per setting. It requires the selected physical PCI device. Both adapters reported DXGI flags `0x0`. WARP and software aliases are excluded. The code paths are packed `v_cvt_pkrtz_f16_f32`, single-result `v_cvt_f16_f32` after setting MODE bits 3:2 to `3`, and the same single-result operation after setting MODE bits 3:2 to `0` as the nearest-even control. The inputs reach the shader via root constants. [Fixture](rtz_native_5343.rs) · [Guest assembly generator](prepare.py)

| Check | NVIDIA unset | NVIDIA `1` | AMD unset | AMD `1` |
| --- | ---: | ---: | ---: | ---: |
| Packed matches toward zero | 22/22 | 12/22 | 22/22 | 22/22 |
| Single MODE RTZ matches toward zero | 22/22 | 12/22 | 22/22 | 22/22 |
| Single MODE RNE matches nearest even | 22/22 | 22/22 | 22/22 | 22/22 |

Both NVIDIA opt-in toward-zero shaders matched nearest even for all 22 inputs. Positive and negative exact inputs, ties with each parity of lower endpoint, non-ties, a half-subnormal tie and finite overflow exercise the conversion. The table shows four representative pairs. [All readbacks](data/readback.tsv) · [Mismatch counts](data/results.tsv)

| Input | Expected RTZ, positive / negative | NVIDIA opt-in, positive / negative |
| --- | --- | --- |
| `±(1 + 3/2048)`, tie | `3c01` / `bc01` | `3c02` / `bc02` |
| `±(1 + 3/4096)`, non-tie | `3c00` / `bc00` | `3c01` / `bc01` |
| `±(3 × 2⁻²⁵)`, half-subnormal tie | `0001` / `8001` | `0002` / `8002` |
| `±70000`, finite overflow | `7bff` / `fbff` | `7c00` / `fc00` |

DXV validated all 12 emitted containers. The dumped runtime DXIL matches each corresponding emitter container byte for byte. NVIDIA opt-in emits two `legacyF32ToF16` calls for packed and one for MODE RTZ. The corresponding VKD3D-Proton SPIR-V has two and one `GLSL.std.450 PackHalf2x16` instructions, respectively. The other ten containers contain zero of those calls. AMD's toggled DXIL and NVIDIA's nearest-even control remain byte-identical across the two settings. [DXIL and SPIR-V hashes](data/shaders.tsv) · [Disassembly excerpts](data/lowering.txt)

## Related observations

The VIctory d16-format path already reported this conversion behavior under VKD3D-Proton on RTX 5080 with driver 620.73.04. This reproduction exercises the exact LarpCity PR, its production switch and its two guest instructions. [Prior VKD3D-Proton report](https://gf.openbay.app/Marvisak/VIctory/pulls/2062)

Native Windows is a separate measurement. The PR reports that its conversion test passes on Windows 11 with RTX 4060 driver 616.56. Another native D3D12 measurement on RTX 3070 driver 616.56 and WARP reports `3c01` for `1 + 3/2048` and the maximum finite half values for `±70000`. [PR author’s Windows report](https://github.com/larpcity/larp/pull/5343) · [Native D3D12 conversion observations](https://gf.openbay.app/xcl-dev/xcl/pulls/2033)

The original PR test sets the thread-local test override. Its hardware comparison checks `EnumAdapters1(0)` for NVIDIA after the device has run the shader. It also tries the adapter returned by `EnumWarpAdapter`. Its generated inputs include `0x3f803000` and `0xbf803000`. Those values would be compared when its NVIDIA hardware condition succeeds. This capture uses the targeted fixture and reports the original test's behavior from source inspection. [Original PR test at the pinned head](https://github.com/larpcity/larp/blob/039abdc2d9134c0ef3c8f2856c4d37572ffb4377/crates/larp-shader/src/emit/buffer_tests.rs#L188-L248)

## Reproduce

Run `python3 verify.py | diff -u data/results.tsv -` from this directory to verify the recorded raw words against an independent integer oracle. The oracle searches the exact finite half grid in integer units of `2⁻¹⁴⁹`, compares distances for nearest-even ties and applies the signed endpoints for finite overflow.

To generate the containers and repeat the hardware replay, set `LARP_REPO` to a clone with the pinned commit. For this Wine run use Python 3.12+, Clang 21 with the AMDGPU assembler, Rust with the Windows GNU target, MinGW-w64, a provisioned Wine prefix with DXVK/VKD3D-Proton and Microsoft DXC/DXV. The measured build used Rust 1.100.1 and the MinGW linker flags `-Clink-arg=-static -Clink-arg=-luuid`.

```sh
python3 prepare.py "$LARP_REPO"
(
    cd source-head
    cargo +1.100.1 test --locked -p larp-shader --lib --no-run \
        --target x86_64-pc-windows-gnu --message-format json
) > build.json
export RTZ_EXE="$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test and .executable!=null) | .executable' build.json)"
RTZ_WINEPREFIX="$NVIDIA_PREFIX" RTZ_VULKAN_ICD="$NVIDIA_ICD" bash run.sh nvidia
RTZ_WINEPREFIX="$RADEON_PREFIX" RTZ_VULKAN_ICD="$RADEON_ICD" bash run.sh radeon
```

`RTZ_WINE`, `RTZ_DXV`, `RTZ_DXC` and `RTZ_WINDOWS_DXIL` select the tools when their paths differ. `RTZ_PCI` overrides the expected physical device identifier for another adapter. Results are written to `capture/<gpu>/<setting>`. Pair each emitted DXIL with the matching byte-identical runtime DXIL dump and disassemble its sibling SPIR-V using `spirv-dis`.
