# F32 `mad` precision control

The same runtime operands went through three Shader Model 6.6 compute shaders. They use ordinary HLSL `mad`, HLSL `mad` with a `precise` result, and explicit multiply and add with a `precise` result. Microsoft DXC/DXV 1.10.2611.19 compiled and validated all three. The ordinary and precise `mad` DXIL both call opcode 46 (`FMad`). The precise variant adds `!dx.precise !{i32 1}` to that call. VKD3D-Proton `020fc9441762f67+` from GE-Proton11-16 emits `GLSL.std.450 Fma` for both and adds `NoContraction` to the precise result. Its separate variant emits `OpFMul` and `OpFAdd` with `NoContraction` on both. See the actual [DXIL disassembly](results/dxil) and matching runtime SPIR-V from [RADV](results/spvasm-radeon) and [NVIDIA](results/spvasm-nvidia).

| Physical D3D12-through-Vulkan adapter | `mad` | `precise mad` | Precise multiply and add |
| --- | ---: | ---: | ---: |
| AMD `1002:13c0`, RADV 26.2.4 | 14/51 | 51/51 | 14/51 |
| NVIDIA RTX 5060 Laptop GPU `10de:2d59`, 580.178.04 | 51/51 | 51/51 | 14/51 |

The table counts finite results matching the single-rounding oracle. Exactly 37 of the 51 finite triples distinguish fused and separately rounded results. Each of the six dispatch paths matched all 80 zero-factor controls, with non-NaN values checked bitwise including signed zero, and NaNs checked by class. For `3f800001 × 3f800001 + bf800002`, RADV returned `00000000` for ordinary `mad` and `28800000` for precise `mad`. Both `mad` variants returned `28800000` on NVIDIA. The explicit separate shader returned `00000000` on both.

The native Vulkan control on the same RADV adapter changes only `OpDecorate %candidate NoContraction` on its `GLSL.std.450 Fma`. It likewise moves from 14/51 to 51/51 fused agreement; the independent `OpFmaKHR` stays at 51/51 and explicit multiply-add stays at 14/51. These findings apply to the tested adapters and drivers. The HLSL `mad` documentation allows either fused or non-fused implementations for precise `mad` subject to consistent results on a given hardware implementation. [HLSL `mad`](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/mad) · [HLSL `precise`](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/precise) · [DXIL `FMad`](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/DXIL.rst#fmad)

## Reproduce with D3D12

Copy this bundle into a scratch directory. Pass absolute paths to the compiler, validator, local `larp` clone, and a fresh checkout path. The prepare script extracts `1243a7b09f00129114726d15fea8db49b944b666` and adds the readback fixture to that extracted copy. The fixture uses the existing `larp-shader` D3D12 compute test harness and checks the vendor ID and hardware-adapter flag before dispatch. On native Windows, run the fixture with a native Rust target. On Wine, build a Windows Rust test binary and launch it with VKD3D-Proton and the desired Vulkan ICD.

```sh
bash build-dxil.sh /absolute/path/to/dxc /absolute/path/to/dxv
python3 prepare.py /path/to/larp /path/to/new/larp-dxc-control
cargo test --manifest-path /path/to/new/larp-dxc-control/Cargo.toml \
  --locked -p larp-shader --lib readback_dxc_precise_mad -- --ignored --nocapture
```

Set `PRECISE_MAD_ROOT` to the directory containing `inputs.tsv` and `dxil/`, `PRECISE_MAD_RESULTS` to a writable output file and `PRECISE_MAD_VENDOR` to `1002` or `10de` to match the selected adapter. Under Wine, pass Windows-visible paths for the fixture's root and output, such as through the `Z:` drive. Set `VKD3D_SHADER_DUMP_PATH` to an existing, fresh native directory to collect the actual translated modules. The inspection script matches each dumped input DXIL to the submitted bytes before validating and disassembling the paired SPIR-V.

```sh
python3 inspect_spirv.py dxil /path/to/vkd3d-dump /path/to/new/disassemblies
```

## Reproduce native Vulkan control

Build `vk_probe.c` with a Vulkan development header exposing `VK_KHR_shader_fma` and link the Vulkan loader. The tested Vulkan driver advertises `shaderFmaFloat32` for the explicit `OpFmaKHR` control. Select the desired ICD for both runs, and use the same `inputs.tsv` as the D3D12 runs.

```sh
cc -O2 -std=c11 -Wall -Wextra -Werror vk_probe.c -lvulkan -o vk_probe
for mode in ordinary precise; do
    spirv-as --target-env vulkan1.2 "vk-fma-$mode.spvasm" -o "vk-fma-$mode.spv"
    spirv-val --target-env vulkan1.2 "vk-fma-$mode.spv"
    ./vk_probe "vk-fma-$mode.spv" inputs.tsv > "vulkan-radv-$mode.tsv"
done
```

`fp_oracle.py` independently builds the same vectors and rounds rational values to binary32. Keep the four readback TSV basenames from `results/` when reproducing the aggregate. The command below also verifies that inputs on every scored readback line agree with the independent vector generator. The two D3D12 TSVs have 393 rows of data each and the two native Vulkan TSVs have 131 rows of data each.

```sh
python3 summarize.py results | diff -u results/summary.tsv -
sha256sum -c results/text.sha256
```

`results/dxil.sha256` records the three signed DXIL containers produced by `build-dxil.sh`. `results/vkd3d-modules.tsv` ties each physical adapter and input container to its validated runtime SPIR-V module by the VKD3D-Proton capture name and the module's binary SHA-256.
