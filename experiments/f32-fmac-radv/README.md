# Ordinary `V_FMAC_F32` rounding in Larp

The canonical GFX10 VOP2 opcode `0x2b` computes a fused multiply-add in both AMD RDNA1 and RDNA2. At Larp `1243a7b09f00129114726d15fea8db49b944b666`, the production emitter lowers this opcode to DXIL `FMad`. The same DXIL gave different results on two devices under GE-Proton 11-16 and VKD3D-Proton `020fc9441762f67+`. [AMD machine-readable ISA](https://gpuopen.com/machine-readable-isa/) [Larp source](https://github.com/larpcity/larp/blob/1243a7b09f00129114726d15fea8db49b944b666/crates/larp-shader/src/emit/lower.rs#L10913-L10937)

## Readbacks

The domain is 51 finite normal-operand triples and 80 zero-factor controls with finite factors, infinity or quiet NaN. The rational oracle rounds binary32 to nearest, ties to even, once after the sum for FMA or twice for a separate multiply and add. Comparisons use exact bits, including the sign of zero, and check only the NaN class when a NaN is expected.

| Path and actual device | Finite cases matching fused / separate | Zero-factor controls matching fused |
| --- | ---: | ---: |
| Native HIP, `gfx1036`, PCI `0000:05:00.0` | 51/51 · 14/51 | 80/80 |
| Larp DXIL, AMD RADV `1002:13c0`, Mesa 26.2.4 | 14/51 · 51/51 | 80/80 |
| Same Larp DXIL, RTX 5060 Laptop `10de:2d59`, 580.178.04 | 51/51 · 14/51 | 80/80 |
| Vulkan `GLSL.std.450 Fma`, same AMD GPU | 14/51 · 51/51 | — |
| Vulkan `OpFmaKHR`, same AMD GPU | 51/51 · 14/51 | — |
| Vulkan separate `OpFMul` + `OpFAdd`, same AMD GPU | 14/51 · 51/51 | — |

For inputs `3f800001, 3f800001, bf800002`, the exact sum is 2⁻⁴⁶, or `28800000`. AMD native HIP and Vulkan `OpFmaKHR` returned that value. Larp's same DXIL returned `28800000` on NVIDIA and `00000000` on RADV. HIP wave32 and wave64 results were byte-identical. Larp's guest wave32 and wave64 variants produced byte-identical DXIL and matching results on each device. DXGI identified both adapters by LUID with software flags clear. [Readback summary](results/summary.txt) [Hashes](results/checksums.txt)

Microsoft DXIL validation passed for all three unique Larp containers. Both VKD3D-Proton paths emitted `GLSL.std.450 Fma` for DXIL `FMad`. The ordinary FMA result had no `NoContraction` decoration. The explicit separate and legacy paths had `OpFMul` and `OpFAdd` with `NoContraction`, plus the DX9 zero rule. See [instruction excerpts](results/instructions.txt).

DXIL `FMad` allows a hardware implementation with separate operations. Its distinct fused `Fma` opcode is defined only for double precision. Vulkan's ordinary GLSL extended instruction also lacks a single-rounding guarantee. `VK_KHR_shader_fma` provides `OpFmaKHR` on a device exposing `shaderFmaFloat32`. RADV advertised and enabled that feature for the native test device. The tested NVIDIA driver advertised no such extension. The native Vulkan result establishes a way to express fused binary32 on this backend. The Larp test still uses the normal DXIL route. [Microsoft DXIL](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/DXIL.rst#fmad) [Microsoft HLSL mad](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/mad) [Khronos shader FMA](https://docs.vulkan.org/features/latest/features/proposals/VK_KHR_shader_fma.html)

The same probe also measures the legacy opcode. The verified RDNA2 operation `V_FMAC_LEGACY_F32` shares its encoding with RDNA1 `V_MAC_LEGACY_F32`. Larp matched explicitly separate legacy arithmetic on both tested devices for all 131 inputs. Native RDNA2 was fused on the same 37 discriminating finite inputs and preserved the DX9 zero controls. Microsoft gives the Xbox Series GPU family as custom RDNA 2. The tested AMD target is `gfx1036`. The precise console ISA revision and actual title shader usage remain unverified. All inputs and shaders are synthetic. [AMD RDNA2 change list](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=11) [Xbox Series X GPU family](https://www.xbox.com/en-us/consoles/xbox-series-x) [Xbox Series S GPU family](https://www.xbox.com/en-us/consoles/xbox-series-s)

## Replay

From this directory, use LLVM Clang 21.1.8, an AMDGPU-enabled LLD, HIP 7 and Python 3.12+. For a native AMD device other than `gfx1036`, use its exact LLVM target. The HIP loader displays the selected GPU. To check wave64, add `-mwavefrontsize64` to both Clang invocations and use different filenames for the result.

```bash
clang --target=amdgcn-amd-amdhsa -mcpu=gfx1036 -nogpulib -cl-std=CL2.0 -O2 -S fmac_probe.cl -o fmac_probe.s
clang --target=amdgcn-amd-amdhsa -mcpu=gfx1036 -c fmac_probe.s -o fmac_probe.o
ld.lld -shared fmac_probe.o -o fmac_probe.hsaco
python3 hip_probe.py fmac_probe.hsaco --table hip.tsv --larp-inputs inputs.tsv
python3 assemble_larp_ops.py
python3 prepare_larp.py /path/to/local/larp /path/to/new/scratch-larp
```

The Rust toolchain's `rust-lld -flavor gnu` is also suitable for the link. The assembler helper writes `larp-ops.bin` from canonical, LLVM-assembled GFX10 words. Point `FMAC_LARP_DIR` to the directory containing that file and `inputs.tsv`. Set `FMAC_OUTPUT` to a new result subdirectory and `FMAC_VENDOR` to the desired vendor ID in hexadecimal (`1002` or `10de`). In the staged Windows checkout, run:

```powershell
cargo test --locked -p larp-shader --lib probe_fmac_legacy -- --ignored --nocapture --test-threads=1
```

For a Wine replay, compile the Windows GNU test binary first with the same Cargo selection flags, the target `x86_64-pc-windows-gnu`, and `--no-run`. Run that binary under the DXVK/VKD3D-Proton prefix with `probe_fmac_legacy --ignored --nocapture --test-threads=1`. Set `FMAC_LARP_DIR` to the Wine path, `VK_DRIVER_FILES` to the hardware ICD you want, and optionally `VKD3D_SHADER_DUMP_PATH` to receive SPIR-V. The fixture writes both DXIL modes and one readback table per run.

To repeat the native Vulkan comparison, use Vulkan headers and SPIRV-Tools with `SPV_KHR_fma` support and select an ICD offering `shaderFmaFloat32`:

```bash
spirv-as --target-env vulkan1.2 vk-fma.spvasm -o vk-fma.spv
spirv-val --target-env vulkan1.2 vk-fma.spv
cc -O2 -std=c11 -Wall -Wextra -Werror vk_probe.c -lvulkan -o vk_probe
head -n 51 inputs.tsv > vk-finite-inputs.tsv
VK_DRIVER_FILES=/path/to/radeon_icd.json ./vk_probe vk-fma.spv vk-finite-inputs.tsv > vulkan.tsv
```

Verify the recorded data without a GPU:

```bash
python3 summarize.py results/hip-gfx1036.tsv results/larp-radv.tsv results/larp-nvidia.tsv --vulkan results/vulkan-radv.tsv
```
