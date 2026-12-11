# Toward-zero half-packing GPU costs

This experiment compares the original integer lowering at [LarpCity PR #5343](https://github.com/larpcity/larp/pull/5343), head `039abdc2d9134c0ef3c8f2856c4d37572ffb4377`, with two corrections. The corrected native helper tests for overshoot after a native conversion, with explicit handling of exceptional values. It uses the production NVIDIA gate with `LARP_F16_RTZ_NATIVE=1`. The scaled integer variant computes half-subnormal mantissas with a bounded multiply by `2²⁴` followed by unsigned truncation. Both its emitter and the original integer emitter run with the switch unset. The [source records](data/sources.tsv) identify the exact files used to build each path. The timed scaled patch has SHA-256 `57cf75aa97895369685aa43d9e25cd4f5b9ac7d7f01cc04b6084f7031d094b00`.

The workload is an original synthetic GFX10 compute program with 16 `v_cvt_pkrtz_f16_f32` instructions per lane. The guest program builds independent signed-normal inputs from runtime roots, a 1,024-lane periodic register pattern, and per-pack mantissa masks. Positive inputs are in `[1, 2)` and negative ones in `(-0.5, -0.25]`. Four wrapping sums retain the 16 packed results in one four-word UAV record at a unique address per lane. These measurements cover normal inputs in a repeated packing workload. Subnormal, overflow and NaN correctness belong to the numerical tests.

The original, corrected and scaled containers have 953, 1,049 and 793 DXIL instructions for this compute workload. DXV validated all five emitted containers. The actual VKD3D-Proton SPIR-V from preflight has 32 `PackHalf2x16` and 32 `UnpackHalf2x16` instructions for corrected and 32 `OpConvertFToU` instructions for scaled. Each runtime DXIL dump matched the emitter's container byte for byte. A clean build from the packaged scripts reproduced the five DXIL containers and binding records without opening a GPU. [DXIL validation and hashes](data/dxil.tsv) · [SPIR-V counts and hashes](data/spirv.tsv) · [Regenerated hashes](data/regeneration.tsv)

## Results

Both cards are physical D3D12 devices through Wine and VKD3D-Proton `020fc9441762f67+` from GE-Proton11-16. The NVIDIA GeForce RTX 5060 Laptop GPU `10de:2d59` used driver 620.73.04 and returned a 1 GHz queue timestamp frequency. AMD Radeon Graphics `1002:13c0` used RADV 26.2.4 and returned 100 MHz. Each of the three comparisons collected its own baseline in the same queue as its candidate. The table reports dispatch medians and the median of the per-pair relative change.

| Device and candidate | Threads per dispatch | Original median, µs | Candidate median, µs | Median paired change | Paired change IQR |
| --- | ---: | ---: | ---: | ---: | ---: |
| RTX 5060 Laptop, corrected native | 16,384 | 2.368 | 1.888 | −19.27% | −26.40% to −8.00% |
| RTX 5060 Laptop, corrected native | 262,144 | 21.056 | 29.664 | +42.60% | +40.97% to +44.12% |
| RTX 5060 Laptop, scaled integer | 16,384 | 1.568 | 1.664 | +4.12% | −7.05% to +14.42% |
| RTX 5060 Laptop, scaled integer | 262,144 | 19.552 | 16.736 | −14.63% | −14.96% to −14.38% |
| Radeon, scaled integer | 16,384 | 65.420 | 54.400 | −16.85% | −16.91% to −16.77% |
| Radeon, scaled integer | 262,144 | 816.840 | 676.100 | −16.87% | −17.18% to −16.55% |

For the small NVIDIA scaled workload, the middle half of paired differences covers both signs. The corrected NVIDIA small workload showed a lower median in both orders, with AB at −16.22% and BA at −22.73%, on dispatches around two microseconds. Its large workload showed a higher median in both orders. The observed tradeoff depends on the measured dispatch size. [Full statistics](data/summary.tsv)

Each comparison has two dispatch sizes. Each size uses two passes with 16 warmup pairs and 64 recorded pairs per pass. The order alternates AB/BA and the second pass starts in the other order. Each size has 128 recorded pairs, evenly split by order. The timestamp bracket covers only GPU dispatch. UAV barriers, buffer copies and host waits are outside the bracket. [NVIDIA corrected raw ticks](data/nvidia-corrected.tsv) · [NVIDIA scaled raw ticks](data/nvidia-scaled.tsv) · [Radeon scaled raw ticks](data/radeon-scaled.tsv)

An untimed verification dispatch for each variant and size starts with a sentinel-filled UAV. The fixture compares every lane word with its expected packed sum from the Python integer oracle. Checks run during preflight and outside each timed pass. This covers 1,114,112 words per variant per pass, 6,684,672 per comparison including its preflight, and 20,054,016 across the three comparisons. The verifier regenerates the expected record digests for both dispatch sizes and checks the complete readback matrix. [Readback records](data/readback.tsv)

## Reproduce

`bash verify.sh` verifies the shipped SHA-256 manifest, recomputes the timing summary from all 768 pairs and verifies the readback digests. To generate fresh DXIL, use Python 3.12+ and Clang 21 with GFX10 AMDGPU assembly support. `LARP_REPO` should name a Git clone containing the pinned revision. The Wine fixture requires a Windows GNU Rust target, MinGW-w64, and DXC/DXV. The measured build used Rust 1.100.1, the MinGW GCC linker, and `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS` set to `-Clink-arg=-static -Clink-arg=-luuid`.

```sh
python3 prepare.py "$LARP_REPO" --scaled-patch apply_scaled.py
export RTZ_RUST_TOOLCHAIN=1.100.1 RTZ_RUST_TARGET=x86_64-pc-windows-gnu
for role in integer corrected scaled; do bash compile.sh "$role"; done

(
  export RTZ_WINEPREFIX="$NVIDIA_PREFIX" RTZ_VULKAN_ICD="$NVIDIA_ICD"
  bash run.sh emit nvidia
  for role in corrected scaled; do
    bash run.sh check nvidia "$role"
    bash run.sh time nvidia "$role"
  done
)
(
  export RTZ_WINEPREFIX="$RADEON_PREFIX" RTZ_VULKAN_ICD="$RADEON_ICD"
  bash run.sh emit radeon
  bash run.sh check radeon scaled
  bash run.sh time radeon scaled
)
python3 analyze.py nvidia-corrected=capture/nvidia/corrected/pairs.tsv \
  nvidia-scaled=capture/nvidia/scaled/pairs.tsv radeon-scaled=capture/radeon/scaled/pairs.tsv
```

Provide separate Wine prefixes with VKD3D-Proton D3D12 and DXGI libraries and select the Vulkan ICD JSON for each. `RTZ_WINE`, `RTZ_DXC`, `RTZ_DXV` and `RTZ_WINDOWS_DXIL` select the tools when their paths differ. `emit` translates and validates containers without opening a D3D12 device. `check` runs the full readback without timestamps and dumps the runtime shader containers. `time` checks both variants and writes a raw paired-tick table. The replay asserts the expected physical PCI adapter, its wave range, the original DXIL identity and identical bindings between variants.
