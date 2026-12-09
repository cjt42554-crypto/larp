# GPU timing for precise F32 multiply-add in Larp

On the measured RADV wave64 compute workloads, the paired median GPU time increased by 0.06% on the dependent chain and 0.40% with four independent accumulators. The RTX wave32 medians were unchanged. All eight central 80% ranges of the paired differences crossed zero. The experiment covers warmed synthetic compute dispatches with positive, exactly representable F32 arithmetic. See [Larp #4565](https://github.com/larpcity/larp/issues/4565).

| Device | Legal guest workload | Baseline median | Precise median | Median paired change | Paired P10 to P90 |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD wave64 | FMA, dependent | 64.88 µs | 64.76 µs | +0.06% | −2.76% to +10.67% |
| AMD wave64 | FMA, four accumulators | 67.14 µs | 66.72 µs | +0.40% | −4.30% to +6.25% |
| AMD wave64 | FMAC, dependent | 72.98 µs | 72.96 µs | +0.14% | −14.39% to +9.11% |
| AMD wave64 | FMAC, four accumulators | 69.90 µs | 70.46 µs | +0.18% | −14.29% to +21.50% |
| NVIDIA wave32 | FMA, dependent | 7.97 µs | 7.97 µs | +0.00% | −4.58% to +5.53% |
| NVIDIA wave32 | FMA, four accumulators | 7.97 µs | 7.97 µs | +0.00% | −5.32% to +5.64% |
| NVIDIA wave32 | FMAC, dependent | 7.97 µs | 7.97 µs | +0.00% | −4.42% to +4.62% |
| NVIDIA wave32 | FMAC, four accumulators | 7.97 µs | 7.97 µs | +0.00% | −4.42% to +3.81% |

Each row uses 48 pairs of D3D12 timestamp intervals after 12 warm-up pairs, with 24 AB and 24 BA pairs in alternating order. The timed interval surrounds one dispatch with 131,072 lanes. A UAV barrier follows each interval. Pipeline creation and readback are outside the intervals. The paired change is the median of the per-pair precise-to-baseline ratios minus one. The deciles describe sample variability. Guest FMA and FMAC encode different instructions and produce identical DXIL within a workload shape and revision. The FMAC rows are repeat measurements of the same compiled workload. [Raw paired timestamps](data/timing)

## Versions and verification

- The baseline is `aad75b9e7399280b8c1227e45706cc50b20812e0`. The test candidate is the exploratory ungated commit `0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449`. The adapted in-tree D3D12 test calls the production GFX10 decode, IR, resource and DXIL pipeline. [Baseline](https://github.com/larpcity/larp/commit/aad75b9e7399280b8c1227e45706cc50b20812e0) · [Exploratory candidate](https://github.com/cjt42554-crypto/larp/commit/0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449)
- Device IDs were `1002:13c0` on a Ryzen 9 9955HX iGPU with RADV 26.2.4 and `10de:2d59` on an RTX 5060 Laptop GPU with NVIDIA 580.178.4. The stack used GE-Proton11-16 with VKD3D-Proton `020fc9441762f67+`, DXVK `a541938e36e0587` and Linux `7.0.0-44-generic`. AMD's logged API, minimum and maximum compiled subgroup sizes were 64 for every measured shader. NVIDIA exposed a minimum and maximum lane count of 32. The shaders declare the corresponding WaveSize and use the physical subgroup lane index in the live output address.
- Each variant emits 32 DXIL FMad operations. Removing the 32 `!dx.precise` attachments and their metadata definition leaves identical disassembly. VKD3D emits 32 GLSL Fma operations on both devices and adds `NoContraction` to all 32 in the candidate. RADV's real disassembly has one `v_fma_f32` and 31 `v_fmac_f32` operations in each variant and each workload shape. The native instruction audit covers RADV. [DXIL hashes and validation](data/dxil-validation.txt) · [SPIR-V and RADV audit](data/shaders.tsv)
- Both multiplicands vary at every step and are dyadic. This keeps all 32 multiply-adds live through RADV lowering. A constant-product pilot let RADV combine repeated updates into one multiply and one FMA on the baseline dependent chain, so the reported workload uses varying factors. The exact rational oracle confirmed all 512 distinct steps have exactly representable products and sums. A separate pass checked all 524,288 output words for every device, workload and variant. [Readback hashes](data/readbacks.tsv)

## Reproduce on Linux with VKD3D-Proton

Use Python 3.12+, Bash, Git, `rg`, `jq`, DXC with `dxv`, SPIR-V Tools, and a Rust/MinGW-w64 cross toolchain with the `x86_64-pc-windows-gnu` standard library. The recorded build used Rust 1.99.1. The Wine prefix must have native VKD3D-Proton and DXVK installed. Export the paths for your runner and prefix before using the harness.

```sh
git clone https://github.com/larpcity/larp.git
git -C larp fetch https://github.com/cjt42554-crypto/larp.git 0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449
kit=/absolute/path/to/this/directory
scratch=/absolute/path/to/new-scratch
python3 "$kit/prepare.py" larp "$scratch"
python3 "$kit/expected.py" "$scratch/oracle"

export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
for variant in baseline exploratory; do
  (
    cd "$scratch/src-$variant"
    CARGO_TARGET_DIR="$scratch/target-$variant" cargo +1.99.1 test --locked \
      --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run --message-format=json
  ) >"$scratch/$variant/build.jsonl"
  jq -er 'select(.reason == "compiler-artifact" and .target.name == "larp_shader"
                 and .executable != null) | .executable' \
    "$scratch/$variant/build.jsonl" >"$scratch/$variant/exe.path"
done

export F32_TIMING_DIR="$scratch"
export F32_TIMING_WINE=/absolute/path/to/wine
export F32_TIMING_PREFIX=/absolute/path/to/vkd3d-prefix
for adapter in radeon nvidia; do
  for variant in baseline exploratory; do
    bash "$kit/run.sh" emit "$adapter" "$variant"
  done
done
bash "$kit/verify.sh"
for adapter in radeon nvidia; do
  F32_TIMING_DIAGNOSTIC=1 bash "$kit/run.sh" measure "$adapter" wave-proof 8
  bash "$kit/run.sh" measure "$adapter" paired
done
python3 "$kit/inspect_outputs.py" shaders "$scratch" --require-full-radv-isa
python3 "$kit/inspect_outputs.py" readbacks "$scratch"
python3 "$kit/summarize.py" "$scratch/results/radeon/paired" --frequency 100000000
python3 "$kit/summarize.py" "$scratch/results/nvidia/paired" --frequency 1000000000
```

The runner defaults to `radeon_icd.json` and `nvidia_icd.json` under `/usr/share/vulkan/icd.d`. Set `F32_TIMING_ICD` for an alternative ICD path and `F32_TIMING_DXC` or `F32_TIMING_DXV` when those tools are outside PATH. On different hardware, adjust the name filter in `run.sh` and the expected device identity in `f32_timing.rs` before exporting the fixtures. The test prints the adapter's queue timestamp frequency.

The NVIDIA rows mark the RADV-only hardware ISA columns as `n/a`.
