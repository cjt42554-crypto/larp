# Native Microsoft WARP MED3 results

Both jobs passed on Microsoft Windows Server 2025 build 26100 with native Microsoft WARP `1414:008c`, software flag `0x2` and host waves of four lanes. Both report WARP and D3D12 Core version `10.0.26100.33648`. The baseline is `9e67deae61b30935407fdf248085f8a98af71c78` and the candidate is `fa1f26aed04d583bda40569ad671839b5c8ba22e`. [Baseline job](https://github.com/cjt42554-crypto/larp/actions/runs/48300225721/job/148290233088) · [Candidate job](https://github.com/cjt42554-crypto/larp/actions/runs/48300225721/job/148290233680)

Each job translated and executed 13 guest instruction shapes, 1,256 inputs and three IEEE states at guest wave32. It verified the raw operand transport control, validated 39 containers with official Microsoft DXV, and logged 3,768 readbacks with the exact SHA-256. All 2,512 outputs and all 26 DXIL containers for IEEE off and untouched were byte-identical across revisions. All 13 explicit-on DXIL containers changed, as did 205 explicit-on outputs.

| Explicit IEEE-on readbacks compared with gfx1036 F32 denorm mode 0 | Input count | Baseline bit-identical | Candidate bit-identical | Candidate differences |
| --- | ---: | ---: | ---: | --- |
| All shapes | 1,256 | 913 | 1,118 | 138 signed-zero signs |
| Dynamic median | 185 | 128 | 154 | 31 signed-zero signs |
| Constant clamp, variable in third operand | 18 | 16 | 18 | 0 |
| Combined input modifiers, output scale and clamp | 189 | 181 | 189 | 0 |

Against the flush reference, all 19 baseline NaN bit differences, 94 NaN class differences and 92 numerical differences outside signed-zero signs disappear. The number of signed-zero differences remains 138. For `V_MED3_F32(-1, +1, sNaN)`, the baseline returns `bf800000` and the candidate returns the native quieted payload `7fc12345`. For the combined modifier/scale/clamp input `(3e800000, be800000, 3f400000)`, the result moves from `3f000000` to `3e800000`, matching both native denorm references.

The fixture also scores guest F32 denorm mode 3, which preserves subnormals. Against that reference the candidate has 979 exact results, 100 signed-zero sign differences and 177 other numerical differences out of 1,256 explicit-on cases. Both reference comparisons describe this WARP adapter and the selected synthetic inputs.

- [Job and module versions](job-provenance.tsv) and [validated DXIL hashes](dxil.tsv).
- [Aggregate scores](aggregate.tsv), [scores by shape and IEEE state](reference-score.tsv), [witnesses](witnesses.tsv) and [all explicit-on changes](changes-on.tsv).
- Complete [baseline readback](baseline-warp.tsv) and [candidate readback](candidate-warp.tsv).
