# Native gfx1036 sampler boundaries for Larp #4426

On physical gfx1036, normalized point sampling with `TRUNC_COORD` clear crossed the next texel at a half-step of **1/512 of a texel**. The experiment measured 244 point results with the bit clear. All 244 match rounding to a 1/256 grid followed by discarding the fractional texel bits. The 1/64 grid used by #4426 at `a905289e` predicts 70 of those results differently. With `TRUNC_COORD` set, all 244 point results match truncation. The hardware observation applies to this tested RDNA2 revision. The console sampler's grid remains unverified. [PR #4426 at the reviewed head](https://github.com/larpcity/larp/pull/4426) · [Review discussion of the 1/64 model](https://github.com/larpcity/larp/pull/4426#discussion_r4854275403)

## Boundary witnesses

The native probe uses `R32_FLOAT` 32×4 and 20×4 images, with texel `(x,y)` holding exactly `x + 128*y`. `v=0.125` selects the center of row zero, and `lod=0` selects the single allocated level. Inputs in these tables are the exact binary32 U bits. The native result is the texel X.

| Width and edge | U bits | Location | Bit 27 clear | Bit 27 set | 1/64 model with bit clear |
| --- | --- | --- | ---: | ---: | ---: |
| 32, x=5 | `3e1fbfff` | one ULP below the 1/128 midpoint | 4 | 4 | 4 |
| 32, x=5 | `3e1fc000` | exactly 1/128 below the edge | 4 | 4 | 5 |
| 32, x=5 | `3e1fc001` | one ULP above the 1/128 midpoint | 4 | 4 | 5 |
| 32, x=5 | `3e1fefff` | one ULP below the 1/512 midpoint | 4 | 4 | 5 |
| 32, x=5 | `3e1ff000` | exactly 1/512 below the edge | 5 | 4 | 5 |
| 32, x=5 | `3e1ff001` | one ULP above the 1/512 midpoint | 5 | 4 | 5 |
| 20, x=10 | `3efff333` | closest float below the 1/512 midpoint | 9 | 9 | 10 |
| 20, x=10 | `3efff334` | closest float above the 1/512 midpoint | 10 | 9 | 10 |
| 20, x=10 | `3effeccd` | 0.0029295683 below the edge | 9 | 9 | 10 |
| 20, x=10 | `3effe99a` | 0.0034177303 below the edge | 9 | 9 | 10 |

The same boundaries hold with `MIP_FILTER=none` and `MIP_FILTER=point` on these single-level images. The sample set includes coordinates on both sides of each edge, negative normalized U with repeat addressing, and corners formed by multiplying by a binary32 reciprocal. Point outputs alone cannot distinguish ties-to-even from half-up at an integer texel boundary. The adjacent fractional-grid midpoint probes use **linear spatial filtering** with each texel storing its X coordinate. With bit 27 clear, midpoints adjacent to the even weights 0/256 and 2/256 select those even weights, and the neighboring binary32 values select the expected adjacent weights. All 16 bit-clear linear results match ties-to-even at 1/256 precision. All 16 bit-set linear results match truncation at that precision.

## Hardware and sampler inputs

The HIP runtime reports `gfx1036` on PCI `1002:13c0`. Linux AMDGPU IP discovery independently reports GC 10.3.6 and PCI revision `d8`. The experiment uses HIP 7.1 build 52801 with no architecture or sampler override. The two image allocations remain live with distinct owned HIP array handles. The probe verifies each texture object's backing array using `hipGetTextureObjectResourceDesc` and verifies that its HIP input/output buffers belong to the selected device. The sampler comparison uses initialized resources from this process. [LLVM GFX10.3 target identifiers](https://llvm.org/docs/AMDGPUUsage.html#processors)

The compiler-generated public `tex2DLod` control and a separately written native `image_sample_l` using its unchanged HIP image and sampler words agree in all 520 rows. The third sample uses the same live image resource and the specified immutable four-dword sampler. The code object disassembles to three genuine `image_sample_l` operations on the AMD target. [AMD HIP texture functions](https://rocm.docs.amd.com/projects/HIP/en/docs-7.0.2/doxygen/html/group___texture.html) · [LLVM RDNA2 instruction syntax](https://rocmdocs.amd.com/projects/llvm-project/en/latest/LLVM/llvm/html/AMDGPU/AMDGPUAsmGFX1030.html)

| Control | Word 0 with bit clear | Word 1 | Word 2 | Word 3 |
| --- | --- | --- | --- | --- |
| Point XY, no mip filter | `00000092` | `00000000` | `00000000` | `00000000` |
| Point XY with point mip filter | `00000092` | `00000000` | `04000000` | `00000000` |
| Point XY with X repeat, no mip filter | `00000090` | `00000000` | `00000000` | `00000000` |
| Linear XY, no mip filter | `00000092` | `00000000` | `00500000` | `00000000` |

Each paired case changes only word 0 bit 27 (`08000000`). The point settings select XY magnification and minification value 0. The linear spatial setting uses value 1 in both fields. Point mip filtering uses value 1 at word 2 bits 26–27. The point experiment directly measures the adjacent texel choices, independently of RADV or VKD3D's sampler policy and the PR's model. [GFX10 sampler descriptor fields](https://chromium.googlesource.com/chromiumos/third_party/mesa/+/refs/heads/stabilize-13982.70.B-chromeos-amd/src/amd/registers/gfx10-rsrc.json) · [AMD sampler filter enums](https://www.amd.com/content/dam/amd/en/documents/radeon-tech-docs/programmer-references/SI_3D_registers.pdf#page=163) · [Mesa RADV sampler option](https://docs.mesa3d.org/drivers/radv.html)

Both `hipMallocMipmappedArray` and the driver-style `hipMipmappedArrayCreate` returned `hipErrorNotSupported` on the tested Linux HIP stack. The experiment therefore measured no native interlevel LOD bias, view restriction, or mip blending. The tool has separate tests for these when mipmapped array creation and upload are supported. The reviewer's Mesa/VKD3D texture tests exercise their own host drivers above L0. [HIP status code](https://rocm.docs.amd.com/projects/HIP/en/docs-7.1.0/reference/error_codes.html) · [ROCm mipmap capability check](https://sources.debian.org/src/rocm-hipamd/6.4.3-5/hipamd/src/hip_memory.cpp)

## Reproduce

Use an AMD `1002:13c0` system with the Linux HIP 7 runtime and Clang/LLVM 21. The test rejects other PCI IDs or architectures. `PROBE_HIP_PATH` identifies the HIP include root, `PROBE_DEVICE_LIBS` the AMDGPU bitcode directory, and `PROBE_LLD` and `PROBE_OBJDUMP` the tools. `rust-lld` also works as the linker. On the Ubuntu test host the HIP development headers and ROCm LLVM bitcode were unpacked under `tooling/usr` from `libamdhip64-dev`, `libhsa-runtime-dev`, and `rocm-device-libs-21`.

```sh
bash build.sh
./point-host point.hsaco > native.tsv 2> native.log
python3 analyze.py native.tsv --out local-results
```

The archived data and summary can be verified offline.

```sh
sha256sum --check SHA256SUMS
python3 analyze.py results/native.tsv --out rechecked
diff -u results/model-counts.tsv rechecked/model-counts.tsv
diff -u results/witnesses.tsv rechecked/witnesses.tsv
```
