# Matched native GFX1036 and D3D12 point-sampling inputs for Larp #4426

At normalized U `0x3e1fc000`, exactly `(5 − 1/128) / 32`, the native GFX1036 sample reads texel x4. The D3D12 translation from the revised PR tip `a905289e` reads x5 on both tested physical devices. The original PR parent and earlier PR tip `332aebdd` both read x4. These probes use one allocated mip, named LOD zero and a sampler clamped to LOD zero. [PR #4426](https://github.com/larpcity/larp/pull/4426) · [Revised source](https://github.com/larpcity/larp/commit/a905289e0e5417976881691443a802f11e806162)

## Exact-input witnesses

All rows here use a normalized clamp sampler, point spatial filtering and clear `TRUNC_COORD`. Both no-mip and point-mip sampler word encodings produce the same observable results in this one-level texture.

| Width and U | Native GFX1036 x | D3D12 AMD x, parent / original / revised | D3D12 NVIDIA x, parent / original / revised |
| --- | ---: | --- | --- |
| 32, `3e1fbfff` | 4 | 4 / 4 / 5 | 4 / 4 / 4 |
| 32, `3e1fc000` | 4 | 4 / 4 / 5 | 4 / 4 / 5 |
| 32, `3e1fc001` | 4 | 4 / 4 / 5 | 4 / 4 / 5 |
| 32, `3e1fefff` | 4 | 4 / 5 / 5 | 4 / 4 / 5 |
| 32, `3e1ff000` | 5 | 5 / 5 / 5 | 4 / 5 / 5 |
| 32, `3e1ff001` | 5 | 5 / 5 / 5 | 4 / 5 / 5 |
| 20, `3effeccd` | 9 | 9 / 10 / 10 | 9 / 9 / 10 |
| 20, `3effe99a` | 9 | 9 / 10 / 10 | 9 / 9 / 10 |
| 20, `3efff332` | 9 | 9 / 10 / 10 | 9 / 9 / 10 |
| 20, `3efff333` | 9 | 9 / 10 / 10 | 9 / 10 / 10 |
| 20, `3efff334` | 10 | 10 / 10 / 10 | 9 / 10 / 10 |

The first three rows bracket 1/128 texel before the edge. The next three bracket 1/512 texel before it. Across the 196 selected clear-bit records, including both mip encodings, native mismatches in the parent, original and revised translations are 0, 32 and 70 on AMD, and 46, 6 and 54 on NVIDIA. These are edge-probe counts. With the truncation bit set, both PR tips agree with the original parent on each D3D12 device.

## Fixture

The D3D12 and native fixtures use normalized coordinates on 32×4 and 20×4 R32_FLOAT textures with one mip. Texels contain `float(x + 128*y)`. Matched cross-backend probes use V `0x3e000000`, the first row's center. Eight additional D3D12-only probes use V `0x3f200000` and verify the row-2 sentinel. The exact immediate sampler words are in `data/inputs.tsv`. The translated path executes explicit `image_sample_l` and writes the result to a raw UAV. An independently signed DXC shader calls `SampleLevel`. It yields identical readbacks to the original parent's translation on each tested GPU.

The selected native inputs and results in `data/inputs.tsv` come from the PC GFX1036 hardware probe in `data/native-refined.tsv`. The D3D12 physical GPUs are AMD `1002:13c0` with RADV 26.2.4 and NVIDIA `10de:2d59` with driver 580.178.04. Both use VKD3D-Proton build `020fc9441762f67+` from GE-Proton11-16. The three separate test snapshots have identical test-only harnesses and exact production source hashes under `data/source-lock.tsv`. The Larp-derived test code follows the repository's GPL-3.0-or-later license. DXV passed all signed DXIL and all 26 captured SPIR-V modules passed Vulkan 1.3 validation. [GE-Proton11-16](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-16) · [Larp source](https://github.com/larpcity/larp/tree/a905289e0e5417976881691443a802f11e806162) · [Shader capture manifest](data/captures.tsv)

The comparison exercises the transfer of the 1/128 step under matched texture and sampler geometry. Native PC GFX1036 supplies the measured reference for the one-level textures in this data set.

## Verify offline

```sh
python3 verify.py
```

## Reproduce the D3D12 side

Use the pinned public Larp commits, Rust 1.99.1 with the x86_64 Windows GNU target, POSIX-thread MinGW-w64, Python, Bash, jq, GE-Proton11-16, and Microsoft DXC 1.10.2611.19. Point `MIP_DXIL_DLL` at the Windows release's validator DLL. [GE toolchain](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-16) · [DXC](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.10.2611)

```sh
pkg="$PWD"
scratch="$(mktemp -d)"
repo="$scratch/upstream"
ge_files=/path/to/ge-proton/files
export WINEPREFIX="$scratch/ge-prefix"
export MIP_DXIL_DLL=/path/to/windows-dxc/bin/x64/dxil.dll
export MIP_ADAPTER=1002:13c0
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/radeon_icd.json

git init -q "$repo"
git -C "$repo" remote add origin https://github.com/larpcity/larp.git
git -C "$repo" fetch --no-tags --depth=1 origin \
  9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a \
  332aebddf4f6d227c8d7b4ec5cf0192dbba592ac \
  a905289e0e5417976881691443a802f11e806162
python3 "$pkg/fixture/prepare.py" --repo "$repo" --build "$scratch/sources"
rustup target add --toolchain 1.99.1 x86_64-pc-windows-gnu
bash "$pkg/scripts/prepare-ge.sh" "$ge_files" "$WINEPREFIX"
bash "$pkg/scripts/build-control.sh" /path/to/dxc /path/to/dxv "$scratch/control.dxil"
for role in parent original revised; do
    bash "$pkg/scripts/build-ge.sh" "$scratch/sources" "$scratch/targets" "$role"
    exe="$(cat "$scratch/targets/$role/executable")"
    unset MIP_SIGNED_CONTROL
    if [ "$role" = parent ]; then export MIP_SIGNED_CONTROL="$scratch/control.dxil"; fi
    bash "$pkg/scripts/run-ge.sh" "$ge_files/bin/wine" "$exe" "$pkg/data/inputs.tsv" "$scratch/results/$role"
done
```

Repeat with `MIP_ADAPTER=10de:2d59` and the NVIDIA ICD for the second comparison. The harness verifies the adapter identity and writes the readback TSV, signed emitted DXIL, and driver shader captures into each run directory.
