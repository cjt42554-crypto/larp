# How VKD3D-Proton versions handle precise FP32 FMad

The stock VKD3D-Proton v3.1 release and GE-Proton11-16's newer VKD3D-Proton build ran the same three signed DXC shaders on the same two physical GPUs. All four runs used the same GE Wine and DXGI, independent Wine prefixes for the two runtime builds and fresh work directories per GPU. The executable named `larp.exe` is the synthetic Rust test fixture with no title files. Wine's loader traced the native `d3d12core.dll` and the runtime printed its actual build in each run.

| D3D12 runtime and physical GPU | Ordinary FMad | Precise FMad | Precise separate multiply and add |
| --- | ---: | ---: | ---: |
| Official v3.1 `4522cc1`, AMD Radeon `1002:13c0` | 14/51 | 14/51 | 14/51 |
| Official v3.1 `4522cc1`, NVIDIA RTX 5060 Laptop `10de:2d59` | 51/51 | 14/51 | 14/51 |
| GE `020fc944`, AMD Radeon `1002:13c0` | 14/51 | 51/51 | 14/51 |
| GE `020fc944`, NVIDIA RTX 5060 Laptop `10de:2d59` | 51/51 | 51/51 | 14/51 |

The table counts bitwise agreement with single rounding for 51 finite cases. Exactly 37 distinguish fusion from a multiplication rounded before adding. Every path also agrees with both reference models for 80 zero-factor controls, with signed zeros checked by bit pattern and NaNs checked by class. The NVIDIA control on v3.1 takes both finite cancellation witnesses from ±2⁻⁴⁶ with ordinary FMad to zero with precise FMad. The GE build returns ±2⁻⁴⁶ for precise FMad on both physical GPUs. The GE readbacks with the executable named `larp.exe` were byte-identical to the earlier readbacks under the Cargo test executable's original basename.

The VKD3D-Proton shader dumps contain the exact signed DXIL and the SPIR-V consumed by Vulkan. Both versions emit one undecorated `GLSL.std.450 Fma` for ordinary FMad. Stock v3.1 emits `OpFMul` plus `OpFAdd` for precise FMad, decorating both results with `NoContraction`. GE emits one `GLSL.std.450 Fma` decorated with `NoContraction`. Both emit two decorated operations for the explicit separate control. All 12 SPIR-V modules validated for Vulkan 1.3. [Per-variant results and SHA-256 hashes](results/summary.tsv)

This follows the independent implementation change in dxil-spirv. Official v3.1 uses `8b48f0e0`, while GE's base `020fc944` uses `993e868a`, which includes the removal of the precise-FMad split branch. The shader itself supplies the precision metadata. Under stock v3.1 the application quirk for the fused form is assigned to `DS2.exe`. This experiment uses the real `larp.exe` basename and normal options. [Official v3.1](https://github.com/HansKristian-Work/vkd3d-proton/releases/tag/v3.1) · [Old converter](https://github.com/HansKristian-Work/dxil-spirv/blob/8b48f0e0392d76be4fdcea2a3ba3ea99dddaae5b/opcodes/dxil/dxil_arithmetic.cpp#L50-L93) · [Converter change](https://github.com/HansKristian-Work/dxil-spirv/commit/114e664efca411c926380b2f3bd1930c1faeaf4d) · [New converter](https://github.com/HansKristian-Work/dxil-spirv/blob/993e868a4613967770ce749180fe8f5472c134a4/opcodes/dxil/dxil_arithmetic.cpp#L50-L75)

## Reproduce

Use an x86-64 Linux host, GE-Proton11-16, Microsoft DXC and DXV 1.10.2611.19, the Vulkan SDK tools, Git, Python 3.12 or newer, MinGW and the Windows GNU target for Rust 1.99.1. Copy this directory to an ordinary writable location. Use absolute paths throughout. The recorded Vulkan drivers were RADV 26.2.4 and NVIDIA 580.178.04. DXVK logged `a541938e36e0587` on every run.

```sh
pkg="$PWD"
scratch="$(mktemp -d)"
proton_files=/path/to/GE-Proton11-16/files
larp=/path/to/larpcity-larp-clone
curl -fL -o "$scratch/vkd3d-proton-3.1.tar.zst" \
  https://github.com/HansKristian-Work/vkd3d-proton/releases/download/v3.1/vkd3d-proton-3.1.tar.zst
# The prefix script checks the GitHub release asset SHA-256 before extraction.
bash "$pkg/prepare-prefixes.sh" "$proton_files" "$scratch/vkd3d-proton-3.1.tar.zst" "$scratch/run"
bash "$pkg/fixture/build-dxil.sh" /path/to/dxc /path/to/dxv
(cd "$pkg/fixture" && sha256sum -c dxil.sha256)
python3 "$pkg/fixture/prepare.py" "$larp" "$scratch/source"
cd "$scratch/source"
export CARGO_TARGET_DIR="$scratch/target"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc
export CC_x86_64_pc_windows_gnu="$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CARGO_PROFILE_TEST_DEBUG=0
rustup target add --toolchain 1.99.1 x86_64-pc-windows-gnu
cargo +1.99.1 test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run --message-format=json \
  > "$scratch/build.json"
test_exe="$(jq -r 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test and .executable).executable' "$scratch/build.json")"
for version in stock ge; do
  for adapter in radeon nvidia; do
    bash "$pkg/run-control.sh" "$proton_files" "$scratch/run" "$pkg/fixture" "$test_exe" \
      "$version" "$adapter" "/usr/share/vulkan/icd.d/${adapter}_icd.json"
  done
done
python3 "$pkg/check.py" "$scratch/run" "$pkg/fixture/dxil" --disassemble
```

`prepare.py` extracts the public Larp base `1243a7b09f00129114726d15fea8db49b944b666` and adds the test module in a separate source tree. `run-control.sh` creates a new run directory and uses only its given scratch Wine prefix. `check.py` verifies the recorded build and adapter identifiers and compares against two independent rounding outcomes computed with integer-exact rational arithmetic. For another GPU, update the expected PCI IDs in `check.py`. The shader bytes can be checked independently of the GPU by rebuilding the three DXC controls. [DXC and DXV release](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.10.2611)
