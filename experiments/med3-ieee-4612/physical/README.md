# Explicit IEEE mode for GFX10 `V_MED3_F32`

This reproduction tests the Larp candidate at base `9e67deae61b30935407fdf248085f8a98af71c78` with the frozen patch in `with-omod.patch.b64`. The decoded patch has SHA-256 `1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e` and produces `crates/larp-shader/src/emit/lower.rs` with SHA-256 `bb585c62ed7d1a9f92b900120115dd5be7abd5c1fea8985a70a5e19fa3377875`. [Larp issue #4612](https://github.com/larpcity/larp/issues/4612)

## Results

The probe translates 13 shapes through the production GFX10-to-DXIL entry point. Each shape runs with the guest IEEE bit explicitly set, explicitly cleared, and untouched. The shapes cover three runtime operands, one runtime operand in all three positions with two encoded constant bounds, signed-zero bounds, and ABS/NEG/OMOD/CLAMP modifiers. Every shape uses raw root constants and an integer UAV readback. A separate copy shader checks the input ABI with raw signaling NaNs. All inputs are synthetic.

| Physical host configuration | Explicit IEEE mode matched to native gfx1036, base → candidate | New vs base readback with IEEE cleared or untouched |
| --- | --- | --- |
| AMD `1002:13c0`, default | 996/1,256 → **1,238/1,256** | 2,512/2,512 identical |
| NVIDIA `10de:2d59`, default | 932/1,256 → **1,246/1,256** | 2,512/2,512 identical |
| NVIDIA `10de:2d59`, `LARP_HOST_FLOAT=4` | 932/1,256 → **1,246/1,256** | 2,512/2,512 identical |

All three explicit-IEEE configurations matched **185/185** runtime triples and **189/189** inputs in each of the ABS, NEG, OMOD-only, and combined ABS/NEG/OMOD shapes. The AMD reference uses native FP32 denorm preset 0 (flush input/output). The NVIDIA reference uses native preset 3 (preserve), which agrees with that host's unmodified dynamic shader outputs. The CLAMP comparison uses native `DX10_CLAMP=1`, matching the DXIL Saturate behavior for NaNs. The remaining 18 AMD differences are zero signs with encoded `(-0,+0)` bounds. The remaining 10 differences in each NVIDIA setting are subnormals flushed by the output clamp. Those 38 results are all bit-identical to their corresponding base result. Initial guest mode and rendering effects in any title are outside the measured scope.

The 468 generated DXIL containers passed Microsoft DXV 1.10.2611.19. The 156 base/candidate pairs with IEEE cleared or untouched are byte-identical, and the 78 pairs with IEEE explicitly set change. These counts cover both guest wave flags. The physical test uses guest wave32 with `[1,1,1]` groups. Guest wave64 is compile plus DXV only for this candidate. An earlier separate native experiment records actual wave32 and wave64 lane values in the raw matrix. With two finite constant bounds, NVIDIA mask 4 emits two float min/max calls with IEEE cleared or untouched. Explicit IEEE preserves the ordered selection and emits integer signaling-NaN tests with either mask.

### Output scaling control

With native FP32 denorm preset 0, `v_med3_f32 v0, |v1|, -v2, -|v3| clamp mul:2` on `3e800000 be800000 3f400000` returns `3f000000` (0.5) with IEEE cleared and `3e800000` (0.25) with IEEE set. The candidate makes the same change on both physical Larp adapters with either tested mask. A separate native input above 1 returns 1 with IEEE set, confirming that clamp remains active. The native preset 3 also suppresses scaling with IEEE cleared because output denormals are enabled. The `mul:2` probe compares both DX10 clamp settings and isolates scaling from clamp's NaN handling. [AMD RDNA2 operands and output modifiers](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=52)

## Verify the saved evidence

```sh
python3 verify_saved.py
```

This checks the content manifest, the decoded patch fingerprint, and the plain TSV readbacks. It regenerates the arithmetic result and mismatch tables and checks the representative witness rows. `gzip-provenance.tsv` records the archived gzip fingerprint and the exact decompressed fingerprint for each supplied raw TSV. `results/containers.tsv` has one row per base/candidate byte comparison and the individual DXV result. `results/ir-checks.tsv` records the selected DXIL disassembly counts.

## Reproduce the native reference

Use Linux with an AMD `1002:13c0` device, Python 3, Clang/LLVM 21, and HIP 7. Use a universal `lld` or Rust `rust-lld` linker. Clang 21.1.8 and HIP runtime 70152801 were used here. The native code objects and disassemblies are generated locally.

```sh
python3 build.py --clang clang++-21 --lld /path/to/lld --objdump llvm-objdump-21
python3 hip_readback.py --output hip.tsv
python3 candidate/native.py build --lld /path/to/lld --objdump llvm-objdump-21
python3 candidate/native.py run
```

## Reproduce translation and D3D12 readback

Use Rust 1.99.1 with the `x86_64-pc-windows-gnu` target, MinGW-w64 POSIX, Python 3, Bash, Git, and `jq`. Set `MED3_LARP_REPO` to an existing clone. Set `MED3_MINGW` when the compiler tools are outside `PATH`, or `MED3_SYSROOT` for a separate Windows GNU sysroot. For execution, use a Wine prefix with VKD3D-Proton support for D3D12 SM 6.6. Set `MED3_WINEPREFIX` and select `MED3_WINE` when using a specific Wine binary. If several Vulkan drivers are installed, set `MED3_ICD` to the driver manifest corresponding to the adapter for that invocation. The probe checks the D3D12 adapter PCI ID via LUID and disables DXVK's NVIDIA adapter identity masking. These runs used GE-Proton11-16 with VKD3D-Proton build `020fc9441762f67+`, RADV 26.2.4, and NVIDIA 580.178.4.

```bash
revision=9e67deae61b30935407fdf248085f8a98af71c78
export MED3_LARP_REPO=/path/to/larp
export MED3_WINEPREFIX=/path/to/initialized-wine-prefix
radeon_icd=/path/to/radeon_icd.json
nvidia_icd=/path/to/nvidia_icd.json
python3 candidate/vectors.py --llvm-mc /path/to/llvm-mc candidate/inputs
bash candidate/build.sh base "$revision"
bash candidate/build.sh final "$revision" with-omod.patch.b64
for configuration in "amd 0 $radeon_icd" "nv 0 $nvidia_icd" "nv 4 $nvidia_icd"; do
    read -r vendor mask icd <<< "$configuration"
    for checkout in base final; do
        MED3_ICD="$icd" \
            bash candidate/run.sh "$checkout" "$vendor" "$mask" 32 physical
        bash candidate/run.sh "$checkout" "$vendor" "$mask" 64 emit
    done
done
python3 candidate/measure.py --dxv /path/to/dxv --output regenerated
```

`candidate/build.sh` exports the requested commit into an isolated directory, applies the optional candidate patch, and installs the separate test module. To reproduce using a committed candidate, set `MED3_LARP_REPO` to a clone containing that commit and pass its full SHA as the `final` revision without a patch. The disassemblies and runtime data in this package are tied to the source fingerprints above.
