# Paired timing for signed and cutoff-checked point sampling

On the four-sample synthetic workload, the cutoff-checked shader increases paired dispatch time by **10.92–11.08% on Radeon** and by **20.67–20.92% on NVIDIA at 262,144 threads**. It decreases Radeon single-sample dispatch time by 29.38–30.78%. Every workload check produces identical signed and hybrid readback. This comparison starts from the signed integer shader already timed in [`followup/timing/`](https://github.com/cjt42554-crypto/larp/tree/1dc42e523717596690a1a5430f0733b062cddb97/experiments/point-sampler-radv-4426/followup/timing).

## Compared shaders

The **signed** shader selects the target n.8 point-sampling cell with 32-bit integer arithmetic throughout its supported signed range. The **hybrid** shader uses the same signed helper outside `[0,1]`. In that interval and at widths up to 16,384, it computes the cell from the rounded FP32 product. Only when `q = f32(u * width)` falls exactly on `cell - 1/512` does it compute the signed residual of the exact product using the low word. Both pass the selected cell's center to the same point sampler. The signed helper retains the original offset beyond its full supported coordinate or width range. [Hybrid emitter helper](hybrid-helper.rs) [Signed helper](lower-helper.rs)

The same four GFX10 guest instruction sequences are emitted through Larp `e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad`. The signed DXIL containers are byte-identical to the earlier signed timing baseline. Both versions retain the full binding descriptions and one or four `SampleLevel` calls. DXV validates all eight containers. The pinned earlier timing directory supplies the guest assembly, workload, baseline helper, and timing protocol. The signed-address oracle comes from the same published revision's [`followup/portable/`](https://github.com/cjt42554-crypto/larp/tree/1dc42e523717596690a1a5430f0733b062cddb97/experiments/point-sampler-radv-4426/followup/portable). [Container hashes](evidence/emitted.tsv)

## Dispatch measurements

Each dispatch reads a synthetic three-level R32_FLOAT texture. An explicit LOD of 1.25 selects mip 1 with dimensions 80×48 or 96×56. Lane coordinates cover the integer edges `x=1…64` and `y=1…32` after normalization. The four-sample version uses the three neighboring taps to form a per-lane minimum and maximum. Across both sizes, all 196 distinct axis coordinates including the neighboring taps select the intended cell via the common hybrid path.

The original D3D12 DIRECT queue protocol places timestamps immediately before and after each dispatch. Barriers and readback fall outside that interval. Each workload cell runs two passes of 16 warmup pairs and 64 recorded pairs, alternating AB/BA with reversed starting order in the second pass. Each card contributes 1,024 recorded pairs. The reported change is the median of `100 × (hybrid_ticks / signed_ticks - 1)` over pairs. Ranges in the table span both mip sizes. [Raw Radeon ticks](evidence/radeon.tsv) [Raw NVIDIA ticks](evidence/nvidia.tsv) [All workloads, quartiles and AB/BA medians](evidence/summary.tsv)

| Adapter | Samples per lane | Threads | Signed median µs | Hybrid median µs | Median paired change |
|---|---:|---:|---:|---:|---:|
| Radeon | 1 | 16,384 | 7.840–7.880 | 5.480–5.560 | −30.30% to −29.38% |
| Radeon | 1 | 262,144 | 118.800–118.940 | 82.280–82.400 | −30.78% to −30.75% |
| Radeon | 4 | 16,384 | 15.540–15.560 | 17.280 | +11.08% |
| Radeon | 4 | 262,144 | 243.360–243.480 | 269.920–270.020 | +10.92% |
| RTX 5060 Laptop | 1 | 16,384 | 0.736–0.800 | 0.752–0.768 | −4.55%, IQR includes zero |
| RTX 5060 Laptop | 1 | 262,144 | 4.704–4.736 | 4.704 | −0.68% to 0.00% |
| RTX 5060 Laptop | 4 | 16,384 | 0.928 | 0.800 | −13.96% to −9.23%, IQR includes zero |
| RTX 5060 Laptop | 4 | 262,144 | 6.624–6.656 | 8.000–8.032 | +20.67% to +20.92% |

The large NVIDIA four-sample first quartile is at least +20.10% on each size. Both starting orders and both passes support the four-sample slowdown on Radeon and on the large NVIDIA workload. The timing devices were physical Radeon `1002:13c0` with RADV 26.2.4 and RTX 5060 Laptop `10de:2d59` with driver 620.73.04. Both ran GE-Proton11-16 with vkd3d-proton `020fc9441762f67+`. These numbers measure the dispatches on those drivers and this fixture. The workload's coordinates exercise the common hybrid branch. Game frames and different input distributions remain unmeasured.

## Correctness and verification

On each GPU, **all 18,360 signed-address rows match byte-for-byte** between the two versions. The address fixture covers widths 20, 80 and 16,384, five address modes, offsets −8, 0 and +7, and both truncation and by-hash gates. The verifier independently computes 4,365 exact-address results. It compares the remaining 225 fallback and 13,770 unlisted or truncating results to the signed control. Each ordinary fixture pass additionally checks 3,342,336 output words across the two variants. That check ran before timing and in both timed passes. [Address and timing evidence](evidence/)

```sh
bash verify.sh
bash verify.sh --repo /path/to/clone/with/both/recorded/commits
bash verify.sh --emitted /path/to/regenerated/capture
```

The first command verifies the UTF-8 packet hashes, signed-address oracles, readback digests, and timing summary. The optional `--repo` also regenerates and hashes the canonical `git archive --format=tar` input for pinned Larp and the earlier timing directory. It checks the original guest assembler and compares the earlier timing fixture after the `biased` and `center` role names are replaced with `signed` and `hybrid`. The earlier baseline helper and address oracle are included verbatim. The `--emitted` option checks regenerated DXIL, bindings and DXV records against the evidence. [Git trees and archive SHA-256 values](evidence/archives.tsv)

To reproduce, use Python 3.12 or later, Clang 21 with its AMDGPU assembler, Rust 1.100.1 with the `x86_64-pc-windows-gnu` target, MinGW-w64, Wine and DXC/DXV. Set `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER` to the cross linker and `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS` to `-Clink-arg=-static -Clink-arg=-luuid` for the measured build profile. `MIP_WINEPREFIX` selects the provisioned DXVK/vkd3d-proton prefix, `MIP_VULKAN_ICD` selects the physical driver, and `MIP_WINE`, `MIP_DXC`, `MIP_DXV`, and `MIP_WINDOWS_DXIL` can supply the executable and validator paths.

```sh
python3 prepare.py "$LARP_REPO"
export MIP_RUST_TARGET=x86_64-pc-windows-gnu
export MIP_RUST_TOOLCHAIN=1.100.1
bash compile.sh signed
bash compile.sh hybrid
capture_adapter() (
    export MIP_WINEPREFIX="$2" MIP_VULKAN_ICD="$3"
    bash run.sh emit "$1" && bash run.sh signed-check "$1" && \
        bash run.sh check "$1" && bash run.sh time "$1"
)
capture_adapter radeon "$RADEON_PREFIX" "$RADEON_ICD"
capture_adapter nvidia "$NVIDIA_PREFIX" "$NVIDIA_ICD"
python3 analyze.py Radeon=capture/radeon/pairs.tsv NVIDIA=capture/nvidia/pairs.tsv
```

The `emit` step disables the Vulkan ICD and is sufficient to reproduce the DXIL container SHA-256 values. The later phases run the selected physical adapter. Measurements are written to `capture/` while the recorded source-only evidence stays in `evidence/`.
