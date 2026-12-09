# Native FP16 through Larp's guest shader emitter

This experiment replays the old #3656 revision `d16447b6d1e642866e3edc62e46e6db6b4b28c42` and tests a local variant with the precise-call serializer from the FP32 experiment. The variant attaches `!dx.precise` to native-half FMad calls for `v_fma_f16`, `v_fmac_f16` and both halves of `v_pk_fma_f16` when the decoded rounding mode is RNE. The precision tag is the only change to those operations. The later PR revision removes native half FMad and retains the f32 intermediate. [Exact original revision](https://github.com/larpcity/larp/commit/d16447b6d1e642866e3edc62e46e6db6b4b28c42) · [Follow-up issue scope](https://github.com/larpcity/larp/commit/fee3e81a7bbb67d974b1456e0eb1bbb494948e5c) · [Local experiment patch](marked-rne.patch)

## Results

The reference is Berkeley SoftFloat RNE, using the same 3,305 triples as the standalone HLSL control. Arithmetic NaN payloads compare by class. All other numbers and the untouched high word of scalar destinations compare bit-for-bit. One dispatch per input selects either a single thread with uniform root constants or a full wave that exchanges the two test inputs between alternate lanes and writes to distinct addresses.

| Adapter and shader | Original matches fused | Marked matches fused | Arithmetic comparisons per version |
| --- | ---: | ---: | ---: |
| AMD RADV, single-thread groups | 11,404 | **13,220** | 13,220 |
| AMD RADV, lane-varying wave32 | 423,040 | 423,040 | 423,040 |
| AMD RADV, lane-varying wave64 | 846,080 | 846,080 | 846,080 |
| RTX 5060 Laptop, lane-varying wave32 | 320,256 | 320,256 | 423,040 |

The AMD single-thread original matches separate FP16 arithmetic on all four output streams. Each stream had 454 results different from the fused reference, all corrected by the tag. The machine-code trace identifies two arithmetic instructions for each original result and a single `v_fma_f16` per marked result. Uniform and lane-varying shaders both emit native-half GLSL Fma in SPIR-V. The single-thread shader lets the driver choose the subgroup size. The lane-varying shaders request a fixed 32 or 64 lanes in DXIL and store all lane IDs in order in a separate control dispatch. [Machine-code excerpt](amd-machine.txt) · [Single-thread data](uniform.tsv) · [Counts by opcode and arithmetic model](reconstructed.tsv)

The two production versions returned identical raw buffers everywhere in the full-wave tests. Every NVIDIA default result agrees with the model that flushes subnormal input and output. Subnormal behavior with explicit driver denormal controls was measured separately in the HLSL control. The scoped high-word checks all passed.

Each of the 30 submitted DXIL containers passed Microsoft DXV and was paired byte-for-byte with the actual compiled shader dump. Each matched SPIR-V passed Vulkan 1.3 validation and has `NoContraction` on exactly the requested Fma results. The three independent RTZ emission controls and the no-arithmetic wave64 control are byte-identical between the two versions. RTZ was checked by emission, while all arithmetic readbacks in this package use RNE. [Container sizes and hashes](shaders.tsv) · [RTZ control hashes](unchanged-shaders.tsv)

This fixture measured numerical accuracy under GE-Proton11-16, vkd3d-proton base `020fc9441762f67`, AMD DXGI `1002:13c0` with RADV 26.2.4, and NVIDIA DXGI `10de:2d59` with 580.178.04. GPU performance and other runtime implementations remain separate questions. [Device evidence](device-runs.txt)

## Reproduce

Use the Rust Windows GNU target and MinGW linker under Linux, Microsoft's DXC and DXV, SPIRV-Tools, Python 3, and a test Wine prefix with DXVK and vkd3d-proton. Both Rust builds use stock Cargo.

```sh
git clone --no-checkout https://github.com/larpcity/larp.git baseline
revision=d16447b6d1e642866e3edc62e46e6db6b4b28c42
git -C baseline fetch origin "$revision"
git -C baseline checkout --detach "$revision"
git clone --shared baseline marked
git -C marked checkout --detach "$revision"
git -C marked apply "$PWD/marked-rne.patch"
rustup target add x86_64-pc-windows-gnu
bash build.sh baseline
bash build.sh marked
```

The runner takes the same executable and prefix variables as the HLSL test. On multi-adapter machines, point `F16_TEST_ICD` at the chosen Vulkan loader manifest.

```sh
export F16_TEST_PREFIX=/path/to/test-prefix
for variant in baseline marked; do
  for width in 32 64; do
    F16_TEST_ICD=/path/to/amd-icd.json bash run.sh "$variant" radeon "$width"
  done
  F16_TEST_ICD=/path/to/nvidia-icd.json bash run.sh "$variant" nvidia 32
  F16_TEST_ICD=/path/to/amd-icd.json F16_GUEST_UNIFORM=1 RADV_DEBUG=shaders \
    bash run.sh "$variant" radeon 64
done
python3 reconstruct.py > computed-readbacks.tsv
python3 verify_shaders.py > computed-shaders.tsv
```

To regenerate the byte-identity controls, run the same fixture executable with the test filter `emit_guest_half_dxil` and `--ignored --nocapture --test-threads=1`, setting `WAVE64_OUTPUT` to a fresh output directory for each revision. Compare the three `*-rtz.dxil` files and `lane-control.dxil`. The raw binary readback manifest records each file's SHA-256 under `results/`. [Raw binary hashes](readback-hashes.tsv)

Printed DXIL is normalized for whitespace. Blank diff context lines are stored without the leading context marker. The applied source and emitted DXIL hashes in the supplied tables identify the tested versions.
