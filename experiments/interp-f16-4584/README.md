# Raster readback of half-precision interpolation in Larp #4584

The original split baseline ignored the requested destination half and clamp in the tested `v_interp_p2_f16` paths. In an 8×4 synthetic rasterization fixture, it matched **316 of 768** documented zero-OMOD destination-half and clamp cases on each of AMD, NVIDIA, and native Microsoft WARP. The exact #4584 and #2095 heads each matched **768 of 768**. Both the direct vertex-to-pixel pipeline and the path through a passthrough geometry shader ran on all three renderers. [Split PR #4584](https://github.com/larpcity/larp/pull/4584) · [Overlapping PR #2095](https://github.com/larpcity/larp/pull/2095) · [Corrected native WARP verification](https://github.com/cjt42554-crypto/larp/actions/runs/48308167059/job/148317942101)

## Documented destination selection and clamp

Each pixel shader seeds the destination register with high half `0xbeef` and low half `0x1234`. The raster readback exposes each resulting 16-bit word as an exact integer encoded in an R32G32B32A32_FLOAT render target. The four documented input variants exercise both destination halves with clamp on and off, and keep OMOD zero. In both examples below the other half retains its original bit pattern when the destination is honored. [AMD RDNA2 opcode 858 and output fields](https://www.amd.com/content/dam/amd/en/documents/radeon-tech-docs/instruction-set-architectures/rdna2-shader-instruction-set-architecture.pdf)

| Raster witness | Host input | Baseline `(low, high)` | #4584 and #2095 `(low, high)` |
| --- | ---: | ---: | ---: |
| Pixel (4, 1), high destination | 15/16 | `(3b80, beef)` | `(1234, 3b80)` |
| Pixel (4, 0), low destination with clamp | 17/16 | `(3c40, beef)` | `(3c00, beef)` |

## Raw nonzero OMOD host-lowering cases

Five additional variants explicitly set raw nonzero OMOD fields as in the translator unit test. The exact #4584 and #2095 heads agree with the scale-then-clamp-then-narrow model in **960 of 960** rows per renderer. The original baseline matches 40 of 960. Within the five variants, 164 rows distinguish a single narrowing after the output operation from narrowing before it. For example, a raster input of \(3/2^{27}\) with the encoded ×2 modifier produces binary16 `0x0001` in the high half. Narrowing the input first would produce zero before multiplication. LLVM's GFX1036 assembler leaves OMOD out of this f16 instruction. These cases exercise the translated host code for the raw fields. [LLVM instruction definition and `HasOMod` profile](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/llvm/lib/Target/AMDGPU/VOP3Instructions.td#L93-L119)

## Independent reference and source identity

The triangle's vertex inputs produce three affine fields, covering ordinary values including clamp boundaries, binary16 ties and FP16 subnormals. A separately signed DXC pixel shader returns the rasterizer's interpolated float32 value from the same geometry. The independent Python reference takes that actual value, applies exact power-of-two scaling and clamping as appropriate, then converts to binary16 with ties to even. It checks both halfwords in every returned pixel. The expected result uses measured interpolation so it can account for a few float32 ULPs of rasterizer variation near a half-rounding boundary.

The direct DXC control also reports its `f32tof16` result. AMD RADV and Microsoft WARP each match round-toward-zero for all 1,728 inputs. NVIDIA matches round-to-nearest-even for all 1,728. The captured legacy conversions on the two Vulkan drivers use SPIR-V `PackHalf2x16`. The independent exact conversion supplies the shared comparison for the translated shader. [Direct3D conversion rules](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#FloatingPointConversion) · [HLSL `f32tof16`](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/f32tof16)

| Source role | Exact commit |
| --- | --- |
| Original #4584 split baseline | `9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a` |
| #4584 | `2fbb0d2fadec7af7ac0da98e12ad03df0aed5f16` |
| #2095 | `2e7f48ca57c457a10ea4cf59010ea36373713c67` |

The two candidates give byte-identical raw raster readback tables on each renderer. For each source role, the WARP and AMD raw tables also match byte for byte. The #4584 plain low-half shader is byte-identical to the original split baseline for this fixture. Its exact #2095 counterpart has a different DXIL hash and gives the same numerical result. The archived snapshots add a common test-only emission module to the pinned shader translator sources. [Source lock](data/source-lock.tsv) · [Signed shader fingerprints](data/dxil.tsv)

Both physical devices ran GE-Proton11-16 with VKD3D-Proton build `020fc9441762f67+`. The reported physical adapters are AMD `1002:13c0` with RADV 26.2.4 and NVIDIA `10de:2d59` with driver 580.178.04. Microsoft DXV validated 40 emitted and independently compiled DXIL instances. The 116 captured SPIR-V modules all passed Vulkan 1.3 validation and map back to those signed DXIL fingerprints. [Driver capture manifest](data/driver-captures.tsv) · [GE-Proton11-16](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-16)

The native Windows run used WARP `10.0.26100.33648` on Windows Server 2025 and verified DXGI adapter `1414:008c` with software flag `0x2`. The initial Windows attempt reused a Cargo target directory across source roles, which caused its split measurement to execute the baseline shader. The published tables use the corrected run with separate Cargo targets and a signed-DXIL hash check before drawing. All 27 guest shader hashes from corrected WARP match the corresponding physical captures. [Initial run](https://github.com/cjt42554-crypto/larp/actions/runs/48307311892) · [Corrected run](https://github.com/cjt42554-crypto/larp/actions/runs/48308167059/job/148317942101) · [Verified Windows DXIL fingerprints](data/warp-dxil.tsv)

## Verify the readbacks offline

From this directory, run with Python 3.10 or later.

```sh
sha256sum -c data/SHA256SUMS
python3 verify.py radeon nvidia warp
```

The data include the raw RGBA32F readback bits for each adapter, commit, triangle field, linkage, and pixel. The package contains source and numerical tables. The Larp-derived shader fixture follows the upstream GPL-3.0-or-later terms in `LICENSE`. [Larp license](https://github.com/larpcity/larp/blob/2fbb0d2fadec7af7ac0da98e12ad03df0aed5f16/LICENSE)

## Reproduce the physical D3D12 runs

Use Bash, Git, Python, Rust 1.99.1, MinGW-w64 and GE-Proton11-16. Install DXC and DXV 1.10.2611.19 for Linux. `prepare-ge.sh` puts the pinned GE runtime libraries into a new scratch Wine prefix and verifies their hashes. [Microsoft DXC release](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.10.2611) · [GE-Proton release](https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-16)

```sh
pkg="$PWD"
work="$(mktemp -d)"
ge_files=/path/to/ge-proton/files
dxc=/path/to/linux-dxc/bin/dxc
dxv=/path/to/linux-dxc/bin/dxv
export INTERP_WORK_DIR="$work"

git init -q "$work/upstream"
git -C "$work/upstream" remote add origin https://github.com/larpcity/larp.git
git -C "$work/upstream" fetch --no-tags --depth=1 origin \
  9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a \
  2fbb0d2fadec7af7ac0da98e12ad03df0aed5f16 \
  2e7f48ca57c457a10ea4cf59010ea36373713c67
python3 "$pkg/fixture/prepare.py" "$work/upstream" "$work/sources"
bash "$pkg/scripts/build-controls.sh" "$dxc" "$dxv" "$work/modules/control"
bash "$pkg/scripts/build-raster.sh" "$work/interp-raster.exe"
bash "$pkg/scripts/prepare-ge.sh" "$ge_files" "$work/prefix-ge"
for role in base split overlap; do
    bash "$pkg/scripts/build-modules.sh" "$dxv" "$work" "$role"
    bash "$pkg/scripts/run-ge.sh" "$ge_files/bin/wine" "$role" radeon
    bash "$pkg/scripts/run-ge.sh" "$ge_files/bin/wine" "$role" nvidia
done
python3 "$pkg/verify.py" --results "$work/results" radeon nvidia
```

The default physical adapter IDs and Vulkan ICD paths are in `scripts/run-ge.sh`. With Visual Studio x64 C++, PowerShell 7, Python, Rust and the same pinned repository clone, the native Windows replay is `./scripts/run-warp.ps1 /path/to/larp` with `RUNNER_TEMP` set to a fresh writable scratch path. The C++ runner requests `EnumWarpAdapter` and checks the Microsoft vendor and software flag before drawing.
