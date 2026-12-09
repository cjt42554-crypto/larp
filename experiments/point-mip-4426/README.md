# Mip selection and point-sampler coordinates in Larp #4426

The exact #4426 tip can advance a sample by one texel when the sampler chooses a finer mip than the shader names. In a four-level texture, named LOD 3 with sampler MaxLOD 0 or bias −3 samples mip 0 at width 80. The PR queries mip 3 at width 10. Its 1/512-texel step becomes 1/64 of the actual texel, enough to cross the edge when the coordinate is 3/256 of a texel below it. All 158 edge probes in these two sampler states advanced on AMD, NVIDIA and native Microsoft WARP. The original PR parent and the exact inline review suggestion selected the modeled texels in all 158 probes. [Pull request](https://github.com/larpcity/larp/pull/4426) · [Inline review suggestion](https://github.com/larpcity/larp/pull/4426#discussion_r4854275403)

At `u=0x3effeccd`, the original parent and independent DXC `SampleLevel` read mip 0 texel 39 (`0x421c0000`). The exact PR tip reads mip 0 texel 40 (`0x42200000`). The review suggestion reads mip 0 texel 39. With named LOD 0 and bias +1, `u=0x3effe99a` shows the opposite direction. The original parent, exact PR tip and step-only edit read mip 1 texel 19 (`0x44826000`), while the review suggestion reads the modeled mip 1 texel 20 (`0x44828000`).

## Point mip results

| Production source | First matrix, edge matches | Wider gap matrix, edge matches | Wider gap cases only |
| --- | ---: | ---: | ---: |
| Original parent `9135afc8` | 78/262 | 158/342 | 158/158 |
| Exact PR tip `332aebdd` | 78/262 | 0/342 | 0/158 |
| PR tip with just the change from 1/512 to 1/128 | 19/262 | 19/342 | 0/158 |
| PR tip with the exact inline review suggestion | 262/262 | 342/342 | 158/158 |

All four variants match the expected sampled mip and all 24 center controls in each matrix. The first matrix covers integer LOD without bias, positive and negative bias, negative named LOD followed by positive bias, minimum and maximum LOD clamps, and point-mip ties at 0.5 and 2.5. The minimum-LOD case translates `image_sample_lz`. The other cases translate `image_sample_l`. The second matrix substitutes the two wider-gap states for the first matrix's negative-bias and MaxLOD cases. The original-parent guest and independent signed DXC control agree byte-for-byte at each input in both matrices.

## Linear mip filtering with point minification and magnification

The PR's predicate also accepts `MIN_MAG_POINT_MIP_LINEAR`. At `u=0x3effe99a`, the 80-texel and 40-texel levels share an edge. The 1/64-grid model picks x39 in the finer level and x20 in the coarser one. The four possible adjacent tap pairs produce distinct values with mip weights of 0.25 and 0.75.

| Source variant | LOD 0.25, fine and coarse taps | LOD 0.75, fine and coarse taps |
| --- | ---: | ---: |
| Guest model | 39, 20 | 39, 20 |
| Original parent and DXC control | 39, 19 | 39, 19 |
| Exact PR tip | 39, 19 | 39, 19 |
| PR tip with only the larger step | 39, 19 | 40, 20 |
| Exact inline review suggestion | 39, 19 | 40, 20 |

At LOD 0.75 the exact suggestion returns `0x44464000`, while the modeled blend is `0x44463000`. The original parent and exact PR tip return `0x44460000`. All four variants agree with the model at the controls further from the edge. A single effective mip width addresses the point-mip cases. For linear interpolation between levels, coordinates must account for the two sampled widths.

## Fixture and provenance

The fixture owns a one-row R32_FLOAT texture with widths 80, 40, 20 and 10. Each texel is exactly `1024 * mip + x` in float32. The readback records the returned dword and, for point mip filtering, its decoded mip and texel. The UV coordinates are strictly inside the normalized texture domain. The immediate sampler words select clamp addressing, point spatial filters and clear `TRUNC_COORD`. The guest reference models the PC AMD behavior documented by Mesa for that bit, with nearest-even rounding on the 1/64-texel grid followed by dropping the fractional part. The expected mip follows the Direct3D LOD bias and clamping rules, then rounds halves up for point mip selection. The guest reference is a model of the public hardware behavior. The measured readbacks come from D3D12. [Mesa change](https://github.com/chaotic-cx/mesa-mirror/commit/58f25098a0dc4f4976dadacdc4e7a9db42ec0c50) · [Direct3D mip selection](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#MipmapSelection) · [Direct3D LOD calculations](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#LODCalculation)

The two physical adapters are AMD `1002:13c0` (RADV 26.2.4) and NVIDIA `10de:2d59` (580.178.04). On Linux they ran GE-Proton11-16, whose runtime reported VKD3D-Proton `020fc9441762f67+`. The native Windows runners used Microsoft WARP through `IDXGIFactory4::EnumWarpAdapter` and verified `1414:008c` with the software flag. The recorded platform identifiers and raw data are in `data/`. The corresponding full readback tables on the three platforms are byte-for-byte identical. [GE-Proton release](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-16) · [Windows first matrix](https://github.com/cjt42554-crypto/larp/actions/runs/48296569918) · [Windows wider-gap and mip-linear matrices](https://github.com/cjt42554-crypto/larp/actions/runs/48298500080)

All four snapshots use the same test harness. `fixture/prepare.py` verifies the exact production `lower.rs` hashes preserved in `data/source-lock.tsv`. The inline suggestion in `fixture/review-block.txt` is by prikhi. The Larp-derived fixture uses the upstream GPL-3.0-or-later license. The package includes generated numerical tables, source and build scripts. [Original Larp source and license](https://github.com/larpcity/larp/tree/332aebddf4f6d227c8d7b4ec5cf0192dbba592ac)

The independently compiled DXC control has SHA-256 `33f9e59a76f48db5fd652af4eb9dfea75acca3fbd0906dcd37f95daa25d87bf2`. Microsoft DXV validated the emitted DXIL. All 68 Windows-validated guest module instances match their counterparts on both physical cards by byte size and SHA-256. During the first matrix, 50 unique shader captures mapped back to the signed input DXIL and passed Vulkan 1.3 validation. For `image_sample_l`, the exact tip and step-only edit use RoundEven before querying dimensions. The exact suggestion applies Floor to the biased, clamped point LOD plus 0.5 before querying dimensions. For the tested `image_sample_lz` through MinLOD 1, the exact tip and step-only edit query literal mip 0 and the suggestion queries the corrected mip. [Captured shader manifest](data/ge-point-shaders.tsv) · [Windows DXIL validation hashes](data/warp-validated-shaders.tsv) · [DXC and DXV release](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.10.2611)

## Verify the supplied data offline

Run from this directory with Python 3.10 or later.

```sh
python3 verify.py
```

The verifier regenerates the input tables, checks their hashes and emitted values, reconstructs the reported taps, and checks every raw readback for three-platform parity. It checks the recorded SPIR-V fingerprints and instruction counts. Shader binaries and driver logs can be regenerated with the execution commands below.

## Reproduce on a physical GPU with GE-Proton

The commands use Git, Python, Bash, jq, Rust 1.99.1 with the Windows GNU target, a MinGW-w64 toolchain with POSIX threads, and Microsoft DXC and DXV 1.10.2611.19. Install the Linux DXC release below, unpack its corresponding Windows release for the validator DLL, and unpack 64-bit GE-Proton11-16. [GE release assets](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-16) · [Microsoft DXC assets](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.10.2611)

| Official archive | SHA-256 |
| --- | --- |
| `GE-Proton11-16-x86_64.tar.gz` | `dc417e33fe61216e69bae03bea13cc0dba6296909c4ebfd8b165ce62f01cdf6d` |
| `linux_dxc_2026_11_25.x86_x64.tar.gz` | `71ee050836a94a9086dd8dfae37c7aa82e7bec55743f4601c3c38d6fb648f005` |
| `dxc_2026_11_26.zip` | `c3a3a2ae487b80907671eb2b141749a875fe316f50de228d1bf20eb96374f113` |

```sh
pkg="$PWD"
scratch="$(mktemp -d)"
ge_files=/path/to/GE-Proton11-16/files
dxc=/path/to/linux-dxc/bin/dxc
dxv=/path/to/linux-dxc/bin/dxv
export MIP_DXIL_DLL=/path/to/windows-dxc/bin/x64/dxil.dll
export WINEPREFIX="$scratch/prefix-ge"
export MIP_ADAPTER=1002:13c0
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/radeon_icd.json

git init -q "$scratch/upstream"
git -C "$scratch/upstream" remote add origin https://github.com/larpcity/larp.git
git -C "$scratch/upstream" fetch --no-tags --depth=1 origin \
  fa29b64edab86746ee7b1dbbb99984b42e517077 \
  9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a \
  332aebddf4f6d227c8d7b4ec5cf0192dbba592ac
python3 "$pkg/fixture/prepare.py" --repo "$scratch/upstream" --build "$scratch/sources" --with-linear
rustup target add --toolchain 1.99.1 x86_64-pc-windows-gnu
bash "$pkg/scripts/build-control.sh" "$dxc" "$dxv" "$scratch/control.dxil"
bash "$pkg/scripts/prepare-ge.sh" "$ge_files" "$WINEPREFIX"

for variant in base head step review; do
    bash "$pkg/scripts/build-ge.sh" "$scratch/sources" "$scratch/targets" "$variant"
    exe="$(cat "$scratch/targets/$variant/executable")"
    unset MIP_SIGNED_CONTROL
    if [ "$variant" = base ]; then export MIP_SIGNED_CONTROL="$scratch/control.dxil"; fi
    for mode in point wide-point mip-linear; do
        bash "$pkg/scripts/run-ge.sh" "$ge_files/bin/wine" "$exe" "$mode" "$scratch/results/$variant/$mode"
    done
done
```

For NVIDIA `10de:2d59`, set `MIP_ADAPTER=10de:2d59` and use the NVIDIA Vulkan ICD file. Substitute the corresponding ID and Vulkan ICD on another test host. The readback scripts assert the expected physical identity before dispatch. The renderer's shader dumps and run log are in each result directory. The point and wider-gap results are `readback.tsv`; the blend results are `mip-linear.tsv`. `fixture/report.py` summarizes point readbacks and accepts `--expect 366` for the wider-gap matrix. `fixture/report-linear.py` checks and summarizes the blend readback.

## Reproduce on native Windows WARP

In PowerShell 7 with Git, Python, an MSVC x64 build environment, and the Rust toolchain from the pinned Larp sources, run the following from the package directory. The fixture uses the system Direct3D runtime and requires WARP Shader Model 6.6. Its script downloads and verifies the pinned Microsoft DXC release archive.

```powershell
$ErrorActionPreference = 'Stop'
$temp = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
New-Item -ItemType Directory $temp | Out-Null
$upstream = Join-Path $temp 'upstream'
git init -q $upstream
git -C $upstream remote add origin https://github.com/larpcity/larp.git
git -C $upstream fetch --no-tags --depth=1 origin fa29b64edab86746ee7b1dbbb99984b42e517077 9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a 332aebddf4f6d227c8d7b4ec5cf0192dbba592ac
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
foreach ($suite in @('point', 'followup')) {
    foreach ($variant in @('base', 'head', 'step', 'review')) {
        $env:MIP_VARIANT = $variant
        $env:RUNNER_TEMP = Join-Path $temp "$suite-$variant"
        ./fixture/run-warp.ps1 $upstream -Followup:($suite -eq 'followup')
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
}
```

The test verifies Microsoft WARP vendor and software flags before dispatch. The path below each `RUNNER_TEMP` is `warp-point-sampling/output`. It contains per-case readbacks and summary tables.
