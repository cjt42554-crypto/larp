# Larp production F32 shader readback

## Unconditional development experiment

The baseline is Larp `aad75b9e7399280b8c1227e45706cc50b20812e0`. The experimental patch `0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449` marks guest fused F32 operations precise on every host. The test translates LLVM-assembled guest instructions through Larp's production emitter and dispatches the DXIL using the existing `larp-shader` D3D12 harness. The two hardware adapters were AMD `1002:13c0` with RADV 26.2.4 and NVIDIA RTX 5060 Laptop GPU `10de:2d59` with driver 580.178.04. Both used VKD3D-Proton `020fc9441762f67+` from GE-Proton11-16 on Linux. The adapter check verifies the vendor IDs, records the device IDs and rejects software adapters for these runs.

Each ordinary shader runs inputs drawn from 51 finite triples, 80 zero-factor triples and 14 edge cases. The cases exercise signed zeros, NaNs, infinities and cancellation involving the maximum finite value. For each instruction, separate one-thread fixtures use guest wave32 and guest wave64 metadata and give identical counts. Results compare exact F32 bits, including signed zeros, with NaNs compared by class. The literal instructions replace one input with the encoded constant. The scorer uses those effective operands, which can change the number of cases distinguishing fused and separate values.

| Guest operation | RADV baseline fused | RADV precise fused | NVIDIA baseline and precise fused |
| --- | ---: | ---: | ---: |
| `V_FMAC_F32` (e32 and e64), `V_FMA_F32` (with or without two operand negations) | 14/51 each | 51/51 each | 51/51 each |
| `V_FMAAK_F32` | 48/51 | 51/51 | 51/51 |
| `V_FMAMK_F32` | 51/51 | 51/51 | 51/51 |
| `V_MAD_F32` and explicit `V_MUL_F32` + `V_ADD_F32` controls | 14/51 each | 14/51 each | 14/51 each |

All 80 inputs in the zero-factor group match the oracle for every ordinary path and mode. The dynamic fused shapes on RADV move from 10/14 to 14/14 fused agreement on the edge cases. Both controls match the separately rounded model on all 145 cases before and after the patch on both adapters. The complete NVIDIA readbacks are bit-identical before and after. On RADV the patch changes 510 result words, including 80 NaN-to-NaN changes, and 430 words after treating NaNs as a single class.

The paired case directly calls Larp's production helper for the hash-directed guest64-to-host32 path. The helper yields a 32-thread shader which computes two distinct calls per host thread. Five dispatches write all 64 guest lane results to unique DWORD slots in a 256-byte output buffer. Lanes 32–63 invert the sign of the first and third operands. RADV moves from 224/320 to 320/320 fused agreement. NVIDIA matches all 320 fused before and after. Both candidate DXIL calls carry `!dx.precise !{i32 1}`, and both runtime SPIR-V FMA instructions carry `NoContraction`.

All 12 distinct generated DXIL containers passed Microsoft DXV 1.10.2611.19, and all 24 distinct captured runtime SPIR-V modules passed `spirv-val --target-env vulkan1.3`. The [module index](results/modules-unconditional.tsv) maps each instruction and wave to signed and submitted DXIL hashes, VKD3D capture names and SPIR-V hashes. The [readback summary](results/summary-unconditional.tsv) tabulates fused and separate agreement by input group. These are synthetic compute results for the tested driver versions. [Issue #4565](https://github.com/larpcity/larp/issues/4565)

## Native Windows WARP control

The same suite ran separately on Microsoft WARP, DXGI `1414:008c` with the software adapter flag. Its ordinary one-thread cases give 2,320 readbacks in each revision and are bit-identical. All 16 logical DXIL containers in each revision passed DXV. All 12 fused variants gained precise annotations with the unconditional patch. The paired-wave case was omitted for WARP. For dynamic V_FMA and V_FMAC, WARP matches the separately rounded model for all 51 finite triples in both revisions. [WARP baseline job](https://github.com/cjt42554-crypto/larp/actions/runs/48288482367/job/148249375319) · [WARP precise job](https://github.com/cjt42554-crypto/larp/actions/runs/48288482367/job/148249376002)

## Reproduce

Use LLVM equipped with the AMDGPU assembler. The sample uses gfx1036 for FMA and FMAC and gfx1010 for the ordinary V_MAD control. Python 3.12 or newer can stage disposable copies of both sources from a local Larp clone. Compile each version with its own Cargo target directory to prevent reuse of another revision's test executable.

```sh
python3 assemble.py clang > ops.tsv
python3 production_oracle.py > cases.tsv
python3 prepare.py /path/to/larp /path/to/fresh-baseline
git -C /path/to/larp fetch https://github.com/cjt42554-crypto/larp.git refs/heads/fix/precise-f32-fma
python3 prepare.py /path/to/larp /path/to/fresh-unconditional --revision 0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449
```

Build a Windows Rust test binary for each source copy. On Wine, use VKD3D-Proton and select one physical Vulkan ICD at a time. Set `PRODUCTION_F32_DIR` to the directory containing `ops.tsv` and `cases.tsv`, `PRODUCTION_F32_OUT` to a fresh writable output directory, and `PRODUCTION_F32_VENDOR` to `1002` or `10de`. The fixture paths must be Windows-visible, for example through Wine's `Z:` drive. Write VKD3D dumps into the existing native directory `shader-dump/` within each run's output directory by setting `VKD3D_SHADER_DUMP_PATH`.

```sh
cargo test --locked -p larp-shader --lib readback_f32_production \
  -- --ignored --nocapture --test-threads=1
```

Collect the four output directories with the names below. Match each captured module to the actual submitted DXIL by byte equality. The index stores the binary checksums and the disassemblies under their respective checksums. The readback scorer verifies the expected inputs and lane coverage before computing agreements.

```sh
python3 verify_modules.py base-radeon base-nvidia patched-radeon patched-nvidia \
  --precise-run patched-radeon --precise-run patched-nvidia
python3 production_oracle.py results/readback/*.tsv | diff -u results/summary-unconditional.tsv -
```
