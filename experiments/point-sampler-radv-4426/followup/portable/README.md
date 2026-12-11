# Exact texel selection for the scoped point sampler

The `portable-coordinate.patch` experiment replaces the half-subtexel shift from #4426 with a signed, integer calculation of the selected texel. The shader passes that texel's center to the existing point sampler. The translation still uses the sampler's address mode, immediate offset and explicit mip level. The experiment applies to the existing by-hash rule for normalized, explicit-LOD reads with an immediate rounding point sampler. It uses the original shift when the coordinate lies outside −10 to 10 or the dimension lies outside 1 to 16,384. [Larp #4426](https://github.com/larpcity/larp/pull/4426) [D3D coordinate reduction and point sampling](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#ReducingTextureCoordinateRange)

## Physical GPU readbacks

Each row marks a synthetic R32_FLOAT texel with its x position and integer mip tag. Ten setups cover explicit and zero LOD, half-level rounding, positive bias, min/max LOD and clamping to the texture view. Radeon used RADV 26.2.4 on PCI `1002:13c0`. NVIDIA used driver 620.73.04 on PCI `10de:2d59`. Both used GE-Proton11-16 with VKD3D-Proton build `020fc9441762f67+`. The Larp source is pinned to the same commit for all comparisons. [Baseline revision](https://github.com/larpcity/larp/tree/e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad)

| Adapter | Main listed path errors | Exact-center errors | Independent f32-center errors | Mip selection errors |
|---|---:|---:|---:|---:|
| Radeon | 1,050 / 3,160 | 0 / 3,160 | 198 / 3,160 | 0 |
| NVIDIA | 476 / 3,160 | 0 / 3,160 | 198 / 3,160 | 0 |

The separate signed suite uses widths 20, 80 and 16,384, all five D3D address modes and x offsets of −8, 0 and +7. It also samples exact half-grid cutoffs, their adjacent binary32 values, ±10, signed zeros and subnormals. On each adapter, 4,365 applicable reads match the exact point grid, 225 outside the guard match the baseline readback, and all 13,770 unlisted or truncating reads match the baseline bit for bit. Forty-five signed DXIL containers and ten ordinary unlisted containers per adapter have the same bytes as baseline. The textures encode a nonzero value even at texel 0 so that transparent-black border samples can be checked independently. [Signed fixture](point_signed.rs) [Unchanged bytecode digests](results/unchanged-containers.tsv)

The repository's existing point-edge GPU test fails on baseline Radeon and passes with the patch. The complete Radeon Larp shader suite reports 160 passed, 5 failed and 6 ignored at baseline. After applying the patch it reports 161 passed, 4 failed and 6 ignored. The two runs show the same failures in FMA quotient, mbcnt, med3 and legacy multiply. Both NVIDIA runs report 164 passed, 1 failed and 6 ignored, with the same FMA quotient failure. The GPU and layer results cover the tested PC devices and synthetic shaders. [Shader test totals](results/libtest.tsv)

## Texel arithmetic

For a signed scaled coordinate `x = u * dimension`, the integer texel index after rounding onto an n.8 grid is `floor(roundTiesEven(256*x)/256)`. At the cutoff between texels `n-1` and `n`, one candidate grid value is `256*n`, which is always even. This makes the integer texel selection exactly `floor(x + 1/512)` for positive and negative inputs, including the cutoff itself.

For a normal binary32 input with signed significand `M` and biased exponent `E`, the integer part of `512*x` can be recovered by shifting the exact product `M * dimension` right by `141-E`. The patch splits the significand at eleven bits and adds the signed high product to the high part of the low product. Both products fit in 32 bits. The remaining arithmetic shift is clamped at 31 because the intermediate already fits in a signed 32-bit word. After adding one and shifting right by nine, the shader normalizes the selected texel's center and issues the original sample with the active sampler. Signed zero and subnormal inputs select texel 0 before addressing.

The independent fraction model passes 1,962,540 coordinate checks over every width from 1 through 16,384 and 37,625 center, address and offset checks. Its selected cell also matches all 1,236 untruncated reads from the direct PC gfx1036 control on 80-, 40- and 20-texel textures. The included native TSV records these same owned-texture measurements. [Arithmetic and oracle](coordinate.py) [Native control results](results/native-gfx1036.tsv)

## Compiled cost

| Single synthetic l0 kernel | Main | Corrected |
|---|---:|---:|
| DXIL bytes | 2,996 | 3,312 |
| DXIL instructions | 51 | 103 |
| Radeon SPIR-V function operations | 79 | 131 |
| NVIDIA SPIR-V function operations | 78 | 130 |
| RADV ACO instruction count | 66 | 122 |
| RADV ACO code bytes | 328 | 592 |
| RADV ACO reported SGPRs / VGPRs | 108 / 16 | 108 / 16 |
| RADV ACO spilled registers / scratch bytes | 0 / 0 | 0 / 0 |

Microsoft's DXIL validator accepts the 80 named LOD and signed containers on each adapter. The two l0 variants pass Vulkan 1.3 SPIR-V validation on each adapter. The RADV code figures come from compiling the original readback SPIR-V with the same test root bindings. The SPIR-V hashes from compilation match the readback traces. These figures describe untimed compilation of one synthetic shader. [Kernel identities and counts](results/l0-kernels.tsv) [RADV ISA statistics](results/l0-radv-aco.tsv)

## Repeat the checks

Run the independent data and input checks with Python 3.12 or later.

```sh
sha256sum -c SHA256SUMS
python3 verify.py
python3 coordinate.py --native results/native-gfx1036.tsv
```

Prepare two source snapshots from a local Larp clone that contains the pinned commit. Build both with Rust 1.100.1, a Windows target and a matching linker. Compile the separate HLSL controls with DXC. The included fixtures use only synthetic shader instructions and textures.

```sh
python3 prepare.py /path/to/larp ./source-main main
python3 prepare.py /path/to/larp ./source-corrected corrected
mkdir -p controls
for mode in 0 1 2; do
    dxc -T cs_6_6 -E main -DPOINT_PROBE="$mode" -Fo "controls/c$mode.dxil" control.hlsl
    dxv "controls/c$mode.dxil"
done
for source in source-main source-corrected; do
    (
        cd "$source"
        cargo +1.100.1 test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run
    )
done
```

Use a separate prepared Wine prefix for each concurrent run. Select the matching Vulkan ICD and PCI ID. Point `LARP_DXIL` at the official Windows DXIL validator DLL when verifying the Windows library at runtime. The last argument selects the capture suite. Run both `controls` and `signed` for each source role on each adapter. The choice of output directory keeps raw containers separate from the checksum package.

```sh
POINT_REPLAY_WINE=/path/to/wine WINEPREFIX=/path/to/prefix \
    VK_DRIVER_FILES=/path/to/radeon_icd.json \
    bash run-capture.sh /path/to/larp_shader-test.exe ./controls ./readback-mip 1002:13c0 controls

POINT_REPLAY_WINE=/path/to/wine WINEPREFIX=/path/to/prefix \
    VK_DRIVER_FILES=/path/to/radeon_icd.json \
    bash run-capture.sh /path/to/larp_shader-test.exe ./controls ./readback-signed 1002:13c0 signed
```

Optional native ACO statistics use the two l0 containers from the mip captures and the same Radeon ICD. The PSO program loads and compiles each container with the test root bindings in a fresh process.

```sh
x86_64-w64-mingw32-g++ -std=c++20 -O2 -static pso_compile.cpp \
    -ld3d12 -ldxgi -luuid -o pso_compile.exe
POINT_REPLAY_WINE=/path/to/wine WINEPREFIX=/path/to/prefix \
    VK_DRIVER_FILES=/path/to/radeon_icd.json \
    bash radv-native-stats.sh ./pso_compile.exe \
    ./readback-main/l0-guest_listed.dxil ./readback-corrected/l0-guest_listed.dxil ./native-stats
```
