# GFX10 MAC accumulator modifier review

Reviewed #4525 at `94044a903eb0e4c9b6f795582f55059c76b626e9` against AMD's public RDNA1/RDNA2 XML and LLVM 21.1.8. The proposed accumulator modifiers have no documented operand in either ISA description, and the independent LLVM decoder rejects the exact bit combinations used by the PR's host tests. The evidence supports holding the patch until there is a documented guest encoding or a hardware result on the disputed encoding. [PR #4525](https://github.com/larpcity/larp/pull/4525) · [AMD machine-readable ISA](https://gpuopen.com/machine-readable-isa/)

## Encoding

| VOP3 opcode | AMD RDNA1 name | AMD RDNA2 name | Encoded operand fields |
| --- | --- | --- | --- |
| `0x106` | `V_MAC_LEGACY_F32` | `V_FMAC_LEGACY_F32` | `VDST, SRC0, SRC1` |
| `0x11f` | `V_MAC_F32` | Unlisted | `VDST, SRC0, SRC1` on RDNA1 |
| `0x12b` | `V_FMAC_F32` | `V_FMAC_F32` | `VDST, SRC0, SRC1` |
| `0x136` | `V_FMAC_F16` | `V_FMAC_F16` | `VDST, SRC0, SRC1` |
| `0x14b` | `V_FMA_F32` | `V_FMA_F32` | `VDST, SRC0, SRC1, SRC2` |
| `0x34b` | `V_FMA_F16` | `V_FMA_F16` | `VDST, SRC0, SRC1, SRC2` |

The general VOP3 format has per-input ABS and NEG fields. The MAC syntax and opcode operands encode two input sources and a destination. LLVM represents the read of the old destination internally as a tied operand for register dependencies, excludes it from source-two encoding, sets `HasSrc2 = 0` and `HasSrc2Mods = 0`, and inserts zero as the implicit modifier. The VOP3 encoder emits zero for ABS2 and NEG2 on such opcodes. The AMD RDNA2 manual's instruction changes list the removal of non-fused `V_MAC_F32` and replacement of `V_MAC_LEGACY_F32` with the fused opcode. [LLVM MAC profile](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/llvm/lib/Target/AMDGPU/VOP2Instructions.td#L482-L536) · [LLVM VOP3 encoding](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/llvm/lib/Target/AMDGPU/VOPInstructions.td#L228-L248) · [LLVM assembler tied operand](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/llvm/lib/Target/AMDGPU/AsmParser/AMDGPUAsmParser.cpp#L9221-L9232) · [AMD RDNA2 ISA, instruction changes](https://www.amd.com/content/dam/amd/en/documents/radeon-tech-docs/instruction-set-architectures/rdna2-shader-instruction-set-architecture.pdf#page=11)

The independent binary decoder accepts the canonical encodings for all four RDNA1 MACs on `gfx1010`. It accepts the three RDNA2 MACs on `gfx1030`. Across those seven available opcode/target pairs, setting ABS2 in `w0[10]`, NEG2 in `w1[31]`, or both produces zero decoded bytes (21 cases). It also rejects canonical `0x11f` on `gfx1030`. Both real three-input FMA opcodes accept all four modifier combinations on both targets and display the corresponding modifier on explicit `SRC2`. These software checks establish the documented encoding and LLVM behavior. Physical behavior of undocumented encodings remains unmeasured.

## Test scope and adjacent work

The PR includes twelve f32 and five f16 bit assertions on translated host shaders. All seventeen expected changes require a nonzero ABS2 or NEG2 on a MAC. The vectors are good assertions that the new lowering computes its chosen rule. They do not test the guest AMD interpretation of those words. The VOP2 decoder test verifies Larp's extracted field values and the wave32/wave64 agreement. [PR diff](https://github.com/larpcity/larp/pull/4525/files)

#757 already contains the same accumulator-modifier change together with descriptor slot tracking. #4525 is its accumulator-only split. #4489 and #4184 cover a different, documented operation on legal f16 FMA/FMAC opcodes. Their correction to the rounding of the fused result applies to normal FMAC encodings. The relevant code overlap is the f16 FMAC acc-to-result lowering in `crates/larp-shader/src/emit/lower.rs`. [#757](https://github.com/larpcity/larp/pull/757) · [#4489](https://github.com/larpcity/larp/pull/4489) · [#4184](https://github.com/larpcity/larp/issues/4184)

## Reproduce

`check_encoding.py` reads the public AMD XML files extracted as `rdna1.xml` and `rdna2.xml` from the [GPUOpen XML download](https://gpuopen.com/download/machine-readable-isa/latest/), then calls the locally installed `libLLVM.so.21.1` CPU disassembler. Run `python3 check_encoding.py > encoding-comparison.tsv` from this directory. LLVM 21.1.8's assembler also differentiates canonical `v_fmac_f32_e64 v0, v1, v2` from the rejected fourth operand and modified-destination forms in `normal.s` and `changed.s`. All material comes from synthetic instructions and public ISA sources.

The recorded AMD XML release date is 2026-02-20, schema 1.1.1. To reproduce with LLVM 21.1.8 on Linux, extract the two public XML members into the script directory and check their hashes before running the disassembler.

```sh
curl -fL https://gpuopen.com/download/machine-readable-isa/latest/ -o isa.zip
unzip -p isa.zip amdgpu_isa_rdna1.xml > rdna1.xml
unzip -p isa.zip amdgpu_isa_rdna2.xml > rdna2.xml
sha256sum --check sources.sha256
python3 check_encoding.py > reproduced.tsv
diff -u encoding-comparison.tsv reproduced.tsv
```

The dispatcher calls LLVM's disassembler in user space. These checks did not run the disputed instructions on a GPU. The public RDNA documents identify the supported encodings, while any console-specific extension would need its own source or observation.
