# FP16 wave reduction on physical wave32 and wave64

This fixture exercises the Larp GFX10-to-DXIL translator and dispatches the translated shaders through D3D12. The two synthetic patterns include positive and negative normal binary16 terms and adjacent equal-magnitude cancellation. The CPU reference applies round-to-nearest, ties-to-even after each of the six levels of the guest butterfly tree. A second reference implements the same tree with Python binary16 packing. Every enabled lane must store its own result and every disabled lane must preserve the pre-dispatch sentinel `0x55aa5aa5`.

EdouardSence supplied the original public GFX10 DPP, permlanex16 and readlane sequence and initial mask cases. This fixture retains that sequence and adds signed terms, all-lane readback, extra masks and physical-subgroup checks. The measurements use the full commit IDs below. [Original public fixture](https://github.com/larpcity/larp/pull/4633#issuecomment-7584358160) · [Review of the wave32 path](https://github.com/larpcity/larp/pull/4633#pullrequestreview-6263601372)

## #4633 exact-head and base results

- Base `06fed83fc9f52c15dafa1eb145f6e65eaa956650`.
- Head `ddf82b36f84396e828125c4bc4c49011db2ec363`. [PR head](https://github.com/larpcity/larp/commit/ddf82b36f84396e828125c4bc4c49011db2ec363)

| Physical adapter | Host wave | Revision | Guest shape | Dispatches | Active words matching the tree | Inactive words matching the sentinel |
| --- | ---: | --- | --- | ---: | ---: | ---: |
| Radeon `1002:13c0` | 64 | Base and head, each | Full | 12 | 768 | 0 |
| Radeon `1002:13c0` | 64 | Head | Simple masked | 288 | 5,820 | 12,612 |
| RTX 5060 Laptop `10de:2d59` | 32 | Base and head, each | Full | 12 | 768 | 0 |
| RTX 5060 Laptop `10de:2d59` | 32 | Base and head, each | Simple masked | 288 | 5,820 | 12,612 |

The simple masked shape has 24 masks, six operand parameters and two input patterns. Its 288 dispatches include 144 positive, 92 negative, 40 nonempty exact-zero and 12 empty results. Among the 276 nonempty cases, rounding only once would produce a different result in 62. All seven physical runs produced byte-identical readbacks within each fixture shape. The matching digests and canonical copies are in [readback-provenance.tsv](readback-provenance.tsv), [physical-full-readback.tsv](physical-full-readback.tsv) and [physical-masked-readback.tsv](physical-masked-readback.tsv).

The Radeon integrated GPU used RADV 26.2.4. D3D12 reported a supported range of 32 to 64, and RADV recorded the API, minimum and maximum subgroup sizes as 64 for each measured shader. The NVIDIA driver was 620.73.4 and D3D12 reported both wave-lane bounds as 32. DXIL declares `WaveSize=64` and `WaveSize=32` respectively. The GPU fixture verifies the live adapter PCI ID and that its software-adapter flag is clear. VKD3D-Proton `020fc9441762f67+` dumped the exact shader bytecode submitted in each run. [Physical shader metadata](physical-shaders.tsv) · [Driver excerpts](driver-evidence.txt)

## Translation boundaries

| Guest shape | Host wave32 | Host wave64 |
| --- | --- | --- |
| Full 64-thread group | Both revisions compile directly and through the production retry path | Both revisions compile directly and through the production retry path |
| Simple masked 64-thread group | Both direct translations refuse the partial region. Both production translations compile after the existing retry removes a pure EXEC skip | Base refuses both paths. Head compiles both paths |
| Masked 128-thread group with a live scalar write across the EXEC skip | Both revisions refuse both paths | Base refuses both paths. Head compiles both paths |
| Incomplete 48-thread group | Both revisions refuse both paths | Both revisions refuse both paths |

Of 32 paired compile cases, 10 are supported by both revisions, 14 are refused by both, and eight change from refused to supported. The 128-thread scalar-write and 48-thread incomplete shapes cover compilation only. DXC validator 1.10.2611.19 passed all 28 accepted shader artifacts. The 14 physical DXIL submissions match these digests, and the corresponding driver SPIR-V dumps pass `spirv-val --target-env vulkan1.3`. [Compile matrix](compile-matrix.tsv) · [DXIL metadata](dxil-metadata.tsv) · [Guest instruction words](guest/)

## #4743 partial-wave comparison

The alternate head `4d2dd55df95bba731541c0527517b594e3b354bf` retains the ordered tree in a fully participating region. Its partially participating host wave64 path reduces FP32 values over the running lanes and rounds the low half to FP16 once. Both submitted shaders declare `WaveSize=64`, call `waveActiveOp.f32` and compiled with RADV subgroup size 64. [Alternate implementation](https://github.com/larpcity/larp/blob/4d2dd55df95bba731541c0527517b594e3b354bf/crates/larp-shader/src/emit/lower.rs#L3839-L3882) · [Shader metadata](4743-shaders.tsv)

On the same physical Radeon and the same 288 simple-masked dispatches, 62 distinct vectors differed from the guest tree. The differences covered 1,778 of 5,820 active 32-bit output words. All active words matched the one-round reference, and all 12,612 inactive words retained the sentinel. The three-term case with mask `0x0001000080000001` takes binary16 inputs `0x200b` at lane 0, `0x2486` at lane 31, and `0x26fb` at lane 48. Each enabled lane returned `0x2ac3`. The guest tree and #4633 returned `0x2ac4`. [Counts](4743-comparison.tsv) · [Differing vectors](4743-differing-vectors.tsv) · [All readback words](4743-radeon-masked-readback.tsv)

The fixtures isolate low-half reduction correctness for finite normal terms and inactive zeros.

## Reproduce

Install the fixture into a clean scratch copy of one pinned revision with Python 3.10 or later.

```sh
python3 /path/to/fixture/install-probe.py /path/to/revision
cd /path/to/revision
cargo test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run
```

Generated `*.dxil` files appear in the Windows-visible `REDUCE_OUT` directory. Run `emit::buffer_tests::gpu::facial_reduce_probe::compile_matrix` with `--exact --nocapture` to confirm compile statuses, and `emit::buffer_tests::gpu::facial_reduce_probe::physical_outputs` with `--exact --nocapture --test-threads=1` for GPU readback.

Set `REDUCE_PCI=1002:13c0` and `REDUCE_WAVE=64` for the Radeon used here or `REDUCE_PCI=10de:2d59` and `REDUCE_WAVE=32` for the measured NVIDIA device. Substitute the PCI ID of a matching physical adapter as needed. Set `REDUCE_MODE=full` or `REDUCE_MODE=masked`. These runs used GE-Proton11-16 with VKD3D-Proton and DXVK selected in a clean Wine prefix. `VK_DRIVER_FILES` limits discovery to the selected ICD. `VKD3D_SHADER_DUMP_PATH` and `RADV_DEBUG=shaders` record driver shader IDs and subgroup sizes.

The #4743 run intentionally retains the guest-tree assertion. It writes the complete readback before raising the discrepancy. With the submitted readbacks this command verifies the per-lane observations and reconstructs the witness table.

```sh
python3 verify-results.py physical-full-readback.tsv physical-masked-readback.tsv
python3 compare-wide.py physical-masked-readback.tsv 4743-radeon-masked-readback.tsv /tmp/4743-differing-vectors.tsv
sha256sum -c SHA256SUMS
```
