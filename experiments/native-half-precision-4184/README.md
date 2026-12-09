# Native FP16 precise multiply-add on AMD and NVIDIA

DXC 1.10.2611.19 compiled three `half` expressions for Shader Model 6.6 with native 16-bit types. The `precise mad(a,b,c)` expression gives an `FMad` with `!dx.precise`. The explicit `precise a*b+c` gives separate strict `fmul` and `fadd`. All six wave32 and wave64 DXIL containers passed Microsoft DXV. The three inputs and single output use integer-to-half and half-to-integer bitcasts. The validated DXIL and actual driver SPIR-V contain zero floating-point conversions. [HLSL mad semantics](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/mad) · [DXIL precision rules](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/DXIL.rst)

The 3,305 inputs come from the #4184 hardware comparison. An independent Berkeley SoftFloat `f16_mulAdd` run agreed with every original RNE reference. Results compare NaNs by class and all other values by bits, including signed zero. [Original input data](https://github.com/cjt42554-crypto/larp/tree/78934da9ec473c5ae6c1c1d8ac28ea0cb32a07b4/experiments/half-fma-4184) · [SoftFloat source](https://github.com/ucb-bar/berkeley-softfloat-3/tree/7ba7965422693f5f45b41378481f25916673d3b1)

## Physical D3D12 devices under Proton

Each cell gives matches out of 3,305 inputs.

| Adapter and wave size | Ordinary mad against fused | Precise mad against fused | Precise a*b+c against split |
| --- | ---: | ---: | ---: |
| AMD RADV wave32 | 2,851 | **3,305** | 3,305 |
| AMD RADV wave64 | 2,851 | **3,305** | 3,305 |
| RTX 5060 Laptop wave32, default | 2,502 | 2,502 | 3,305 |
| RTX 5060 Laptop wave32, explicit denormal control | **3,305** | **3,305** | 3,305 |

AMD's ordinary `mad` matched the split reference for all 3,305 cases. Of these, 152 have normal operands, normal separately rounded product and normal candidate results with different fused and split bits. Both AMD wave sizes change all 152 to the single-rounded value with precise FMad. For example, `44bd × df40 + 4a9b` changes from `e844` to `e845`. NVIDIA's default ordinary and precise `mad` already pass 152/152 of these normal cases.

AMD's precise fused path passes all 516 cases where subnormal inputs change a normal fused result and all nine cases with a subnormal fused result and zero subnormal operands. NVIDIA's default fused paths match the input-and-output flush model for all 3,305 cases. They flush in both targeted subsets. The separate multiply/add control preserves the same subnormals as the split reference. AMD's precise fused path preserves all 37 positive zero and 22 negative zero fused references. NVIDIA's default fused paths flip the sign of nine zero results with a negative zero fused reference, consistent with the input-and-output flush model. All paths returned NaNs on all 301 cases with a NaN fused reference. [Counts by input and result class](summary.tsv)

## Driver evidence and NVIDIA control

Both physical adapters advertised native 16-bit shader operations. The AMD device was DXGI `1002:13c0` on RADV 26.2.4. The NVIDIA device was DXGI `10de:2d59` on proprietary driver 580.178.04. vkd3d-proton in GE-Proton11-16 reported base commit `020fc9441762f67` from a build with local changes.

The hardware dump of each DXIL container is byte-identical to its explicit submission. Each hardware SPIR-V module passes validation for Vulkan 1.3. Within each device and wave size, the disassembled ordinary and precise FMad modules differ in the embedded DXIL name and the `NoContraction` decoration on their native float16 GLSL `Fma` result. Both separate arithmetic results carry `NoContraction`. AMD gets `DenormPreserve 16` in all variants. The default vkd3d-proton NVIDIA policy omits it to avoid a cross-precision interaction with FP32 behavior. The physical NVIDIA device advertises `shaderDenormPreserveFloat16=true`. [DXIL and driver SPIR-V hashes](spirv.tsv) · [vkd3d-proton device policy at the reported base revision](https://github.com/GloriousEggroll/vkd3d-proton/blob/020fc9441762f67a4176b702f47bfbf7a1972bb4/libs/vkd3d/device.c#L10201-L10236)

The isolated process with `VKD3D_CONFIG=skip_driver_workarounds` got 3,305/3,305 fused RNE matches with both ordinary and precise `mad` on the same NVIDIA hardware. Its SPIR-V differs from the default in exactly the added `DenormPreserve` capability, `SPV_KHR_float_controls` extension and `DenormPreserve 16` execution mode. This is an arithmetic control for the synthetic shader. The documented cross-precision workaround still applies to the default Proton path.

The earlier Larp PR revision `d16447b` sent scalar FMA/FMAC/MAD/MAC and packed FMA through ordinary native-half FMad when its native path was enabled. The follow-up `fee3e81` explicitly moved those operations to the existing f32 path, keeping native add, sub, mul and conversions. The PR's current multiply-add lowering and these HLSL compiler controls are separate experiments. [Earlier native FMad path](https://github.com/larpcity/larp/blob/d16447b6d1e642866e3edc62e46e6db6b4b28c42/crates/larp-shader/src/emit/lower.rs#L11999-L12026) · [Follow-up removal](https://github.com/larpcity/larp/commit/fee3e81a7bbb67d974b1456e0eb1bbb494948e5c)

Rounding toward zero, packed Larp emission, game frame times and native Windows drivers remain unmeasured by this fixture. HLSL `precise mad` allows consistent separate or fused arithmetic. The numerical results are specific to the tested backends. [HLSL mad precision documentation](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/mad)

## Reproduce

The fixture uses a fresh Larp source snapshot at `aad75b9e7399280b8c1227e45706cc50b20812e0` for the Direct3D device, root signature and readback harness. DXC produces the shader under test. The supplied result tables and hashes can be inspected independently of the graphics hardware with Python 3 and `sha256sum`:

```sh
sha256sum -c SHA256SUMS
python3 summarize.py | diff -u summary.tsv -
```

### Linux with Wine and MinGW

Use Git, Bash, Python 3, a Rust toolchain compatible with the pinned workspace, the Windows GNU Rust target, a 64-bit MinGW linker, and Microsoft's `dxc` and `dxv`. Prepare a test Wine prefix with compatible native vkd3d-proton `d3d12.dll` and `d3d12core.dll`, plus DXVK `dxgi.dll`, then point the runner at it. The label for each run checks the actual DXGI vendor and native 16-bit capability.

```sh
git clone https://github.com/larpcity/larp.git larp-source
rustup target add x86_64-pc-windows-gnu
bash build-dxil.sh dxc dxv
bash build-runner.sh larp-source

export F16_TEST_PREFIX=/path/to/test-prefix
# Set F16_TEST_WINE to the Wine/Proton executable if it is not wine on PATH.
F16_TEST_ICD=/path/to/amd-icd.json bash run.sh radeon
F16_TEST_ICD=/path/to/nvidia-icd.json bash run.sh nvidia
F16_TEST_ICD=/path/to/nvidia-icd.json bash run.sh nvidia-explicit-denorm
```

The ICD variable locates the Vulkan loader manifest for each adapter and can be omitted on a machine that selects the intended device by default. Some MinGW installations use a different linker name. Set Cargo's `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER` to that executable when needed. The scripts keep new compiled shaders, build files and readbacks in `repro-dxil/`, a `repro-build.*` directory and `repro-results/`. Set `F16_TEST_DXIL` or `F16_TEST_RESULTS` to choose different output locations. `F16_TEST_RUNNER` accepts an existing test executable.

To regenerate the oracle independently, build Berkeley SoftFloat at the revision linked above. Run these commands in the package with `spirv-val` and `spirv-dis` from SPIRV-Tools on PATH:

```sh
softfloat=/path/to/berkeley-softfloat-3
make -C "$softfloat/build/Linux-x86_64-GCC"
cc -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror -I "$softfloat/source/include" \
  oracle.c "$softfloat/build/Linux-x86_64-GCC/softfloat.a" -o repro-results/oracle
repro-results/oracle < inputs.txt > repro-results/oracle.tsv
python3 summarize.py --oracle repro-results/oracle.tsv --results repro-results > repro-results/summary.tsv
python3 inspect_shader.py > repro-results/spirv.tsv
```

### Native Windows / MSVC

Use the Rust MSVC toolchain and Visual Studio C++ Build Tools. Bash with `python3` on PATH can run the two build scripts above directly. The build script selects the native Windows Rust target by default. It writes the test executable's path to `runner.path`.

To prepare the test without Bash, create a scratch Windows checkout at the pinned revision, copy `f16_native_readback.rs` beside `crates/larp-shader/src/emit/buffer_tests.rs`, and add `include!("f16_native_readback.rs");` inside its `gpu` module. Compile `probe.hlsl` with `dxc -T cs_6_6 -E main -HV 2021 -O3 -enable-16bit-types -D TEST_WAVE=32` (or 64). The three modes use no additional define, `-D PRECISE_MAD=1` and `-D PRECISE_SEPARATE=1`, respectively, with variants named `mad`, `precise-mad`, and `precise-separate`. Validate the outputs with `dxv` and name the final shaders `<variant>-wave<width>.dxil`.

Before running the Windows test, set `F16_TEST_DIR` to this package, `F16_TEST_DXIL` to the compiled shader directory, `F16_TEST_OUTPUT` to a result TSV path, `F16_TEST_VENDOR` to `1002` or `10de`, and `F16_TEST_WAVES` to the requested physical widths (`32,64` or `32`). On Windows with the MSVC test executable built by the script, run:

```powershell
& (Get-Content runner.path) readback_dxc_native_half --ignored --nocapture --test-threads=1
```

From the manually prepared source checkout, run the equivalent Cargo target:

```sh
cargo test --locked -p larp-shader --lib readback_dxc_native_half -- --ignored --nocapture --test-threads=1
```

The saved DXC disassembly omits trailing whitespace. Binary hashes identify the validated modules.
