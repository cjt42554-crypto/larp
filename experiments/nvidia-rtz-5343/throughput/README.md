# PR #5343 conversion throughput and wave size

I measured the opt-in path at `039abdc2d9134c0ef3c8f2856c4d37572ffb4377`. The packed `v_cvt_pkrtz_f16_f32` and scalar `v_cvt_f16_f32` with guest MODE=RTZ both ran on the original emitter. The same test binary emitted the default and `LARP_F16_RTZ_NATIVE=1` translations in independent processes, using the NVIDIA eligibility check on the actual D3D12 adapter. The earlier corrected and scaled experiments provide a separate comparison. [Performance review](https://github.com/larpcity/larp/pull/5343#pullrequestreview-6295556494) · [Earlier correction experiments](https://github.com/cjt42554-crypto/larp/tree/abbfc5abb31483416df98d241fdec23fc2223771/experiments/nvidia-rtz-5343/followup)

The RTX 5060 Laptop (`10de:2d59`, driver 620.73.04) ran **host wave32** for both guest widths. Each timed PSO requested `WaveSize=32` on the physical adapter, whose D3D12 minimum and maximum were both 32. On the Radeon iGPU (`1002:13c0`, RADV 26.2.4), the compiler logs for the exact dumped shader show subgroup size 32 and 64 respectively. The Radeon switch stayed inactive and the two switches emitted identical shaders. Both adapters used GE-Proton11-16 with VKD3D-Proton `020fc9441762f67+` on Linux. [Device records](data/devices.tsv) · [Wave and opcode evidence](data/shaders.tsv) · [Named RADV compiler records](data/radv-subgroups.tsv)

| Adapter | Guest → host wave | Operation | Conversions per dispatch | Off → on, µs | Off → on, Gconv/s | Paired time change | RTZ errors on distinguishing inputs, off → on |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| RTX 5060 Laptop | 32 → 32 | Packed | 16,777,216 | 37.024 → 30.144 | 453.144 → 556.569 | −18.81% | 0 → 49,152 |
| RTX 5060 Laptop | 32 → 32 | Scalar | 16,777,216 | 38.080 → 31.744 | 440.578 → 528.516 | −16.84% | 0 → 49,152 |
| RTX 5060 Laptop | 64 → 32 | Packed | 16,777,216 | 37.088 → 30.432 | 452.362 → 551.302 | −18.21% | 0 → 49,152 |
| RTX 5060 Laptop | 64 → 32 | Scalar | 16,777,216 | 38.464 → 32.064 | 436.180 → 523.242 | −16.88% | 0 → 49,152 |
| Radeon | 32 → 32 | Packed, integer | 16,777,216 | 1390.620 → 1390.620 | 12.065 → 12.065 | +0.00% | 0 → 0 |
| Radeon | 32 → 32 | Scalar, integer | 16,777,216 | 1474.040 → 1474.180 | 11.382 → 11.381 | +0.00% | 0 → 0 |
| Radeon | 64 → 64 | Packed, integer | 16,777,216 | 1387.540 → 1387.660 | 12.091 → 12.090 | +0.01% | 0 → 0 |
| Radeon | 64 → 64 | Scalar, integer | 16,777,216 | 1475.480 → 1475.200 | 11.371 → 11.373 | ≈0.00% | 0 → 0 |

At 1,048,576 conversions per dispatch, the RTX paired medians moved the other way. Guest wave32 measured +16.25% packed and +12.36% scalar. Guest wave64 measured +15.42% packed and +13.19% scalar on the same host wave32. The small guest64 scalar interquartile range crossed zero (−0.24% to +25.27%). The Radeon integer controls stayed near zero at both sizes. The rates are conversions per second within these synthetic dispatches, including their address generation, accumulation and output store. [All 16 result rows and order strata](data/summary.tsv)

The timed inputs are signed binary32 normals exactly representable in binary16. Every post-timing checksum word matched. A separate dispatch emits each half value for the same conversion operands. All 65,536 directly checked halves per configuration agreed on the timing inputs, switch off and on. The distinguishing dataset places the positive input above the half-ULP midpoint and the negative input at the midpoint, with both mantissa parities represented. On RTX, turning the switch on changes 49,152 of 65,536 halves per operation and guest width, and every result agrees with the independent RNE oracle. The integer paths match RTZ in each case. In captured runtime SPIR-V, the active path uses 64 `PackHalf2x16` operations per thread and the integer path uses zero. [Direct correctness records](data/correctness.tsv) · [Prior exact-value examples](https://github.com/cjt42554-crypto/larp/tree/7cfd18695a5eef658ab51fc101a714b6b73f186a/experiments/nvidia-rtz-5343)

## Method and local replay

Each group has 64 threads across all profiles. The packed workload executes 32 guest instructions per thread and the scalar workload executes 64, both producing 64 half values. The repeated inputs depend on root constants and a 1,024-lane register pattern. Each timing shader writes four wrapping sums per thread. Each audit shader stores the 64 individual values in 32 packed words. An inert guest identity swizzle asks the production lowerer for a fixed wave size; the post-translation DXIL and live PSO evidence establish the host size. DXV validated all containers. The emitted byte streams match the runtime DXIL dumps, and the only addition to the pinned source archive is the test module in `buffer_tests.rs`. The PR's gate and shader lowerer were left byte-identical to the original revision. There was no title workload or frame-rate measurement. [Source provenance](data/sources.tsv)

GPU timestamps bracket each dispatch. UAV barriers, copies and fences occur outside those intervals. For each size and operation the harness alternates AB/BA over two passes and reverses the starting variant in the second pass. Each pass skips 16 warm-up pairs and retains 64 timestamp pairs, giving 128 measured pairs per row. The time columns are per-variant medians and the percentage is the median of the relative changes within pairs. The larger RTX workload has the same direction in both passes and both orders for all four rows. [Timestamp records](data)

From this directory, `python3 verify_data.py` verifies the SHA-256 manifest, recomputes the results from 2,048 timestamp pairs, and regenerates the expected conversion and checksum fingerprints. It uses Python 3.10 or newer and the files in this package.

To generate the guest programs and compile the test, use Python 3.12 or newer, a Git clone containing the pinned PR head, Clang with AMDGPU assembly support, and a Rust toolchain with the `x86_64-pc-windows-gnu` target. Put Cargo, Rustc, and the MinGW-w64 cross-tools on `PATH`. A Rustup installation can use `RTZ_RUST_TOOLCHAIN` to select its toolchain. The measured build used Rust 1.100.1, Clang 21.1.8 and the MinGW GCC linker. The scripts place replay output in the caller's work directory.

```bash
export RTZ_WORK_DIR=/path/to/new/rtz-replay
export RTZ_RUST_TOOLCHAIN=1.100.1
rustup target add --toolchain "$RTZ_RUST_TOOLCHAIN" x86_64-pc-windows-gnu
python3 prepare.py /path/to/larp --work-dir "$RTZ_WORK_DIR" --clang clang-21
bash compile.sh
```

The standard Cargo Windows GNU linker and Rustflags variables, and the `CC_x86_64_pc_windows_gnu`, `CXX_x86_64_pc_windows_gnu` and `AR_x86_64_pc_windows_gnu` variables, allow different MinGW executable names or absolute paths. Compilation builds the fixture without dispatching it.

For the physical replay, provide the Wine binary, the Windows `dxil.dll`, and a separate working Wine prefix and Vulkan ICD JSON for each GPU. Each prefix needs VKD3D-Proton and DXGI installed and the usual `Z:` mapping to the host filesystem. The measured runtime was GE-Proton11-16. DXC and DXV are host executables and can be selected with `RTZ_DXC` and `RTZ_DXV` or found on `PATH`. The measured DXC version was 1.10.2611.19.

```bash
export RTZ_WINE=/path/to/wine
export RTZ_DXIL_DLL=/path/to/windows/dxil.dll
export RTZ_DXC=/path/to/dxc
export RTZ_DXV=/path/to/dxv

replay() {
    for wave in 32 64; do
        for mode in emit audit time; do
            bash run.sh "$mode" "$1" "$wave" || return
        done
    done
}

RTZ_WINE_PREFIX=/path/to/nvidia-prefix RTZ_VK_ICD=/path/to/nvidia-icd.json replay nvidia
RTZ_WINE_PREFIX=/path/to/radeon-prefix RTZ_VK_ICD=/path/to/radeon-icd.json replay radeon
python3 analyze.py --work-dir "$RTZ_WORK_DIR" --spirv-dis spirv-dis
python3 freeze.py /path/to/larp --work-dir "$RTZ_WORK_DIR" --output "$RTZ_WORK_DIR/data"
```

The harness uses the adapter LUID to verify PCI ID, physical-device flags and wave capabilities. The analysis checks the measured driver versions. Use `analyze.py --profile nvidia-32`, `nvidia-64`, `radeon-32` or `radeon-64` to analyze a subset. The freeze command collects the four-profile results as source fingerprints and text tables. Loops with fresh hardware samples will produce fresh timestamps.
