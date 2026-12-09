# Magnitude-ordered FastTwoSum for packed binary16 FMA

This experiment changes the residual calculation in #4489's accurate half-FMA lowering. The reference uses TwoSum. The candidate orders the exact binary32 product and the expanded binary16 addend by magnitude, then uses FastTwoSum. Both use the same round-to-odd adjustment and half narrowing. The CPU check found zero rounding differences. The timed candidate was slower on AMD wave64 and flat at the paired median on NVIDIA wave32. [PR #4489](https://github.com/larpcity/larp/pull/4489) [Candidate patch](ordered.patch)

## Results

| Physical device | Workload | TwoSum median | FastTwoSum median | Paired median change | Paired p10–p90 |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD RADV `1002:13c0`, wave64 | Dependent accumulator | 367.56 µs | 375.94 µs | +2.27% | +2.25% to +2.31% |
| AMD RADV `1002:13c0`, wave64 | Four independent accumulators | 366.56 µs | 376.00 µs | +2.58% | +2.54% to +2.61% |
| RTX 5060 Laptop `10de:2d59`, wave32 | Dependent accumulator | 18.21 µs | 18.21 µs | +0.00% | −2.70% to +2.52% |
| RTX 5060 Laptop `10de:2d59`, wave32 | Four independent accumulators | 18.18 µs | 18.18 µs | +0.00% | −2.64% to +2.80% |

After 12 warm-up pairs, the test records 48 alternating AB/BA pairs around each GPU dispatch. Each dispatch has 32,768 invocations and translates 32 packed FP16 FMAs per invocation, with a 16-byte store. AMD used 512 groups of 64 under RADV 26.2.4, with a 100 MHz timestamp clock. NVIDIA used 1,024 groups of 32 with driver 580.178.04 and a 1 GHz timestamp clock. Both used GE-Proton 11-16 and VKD3D-Proton `020fc9441762f67+`. The DXIL declares `WaveSize` and feeds the live wave lane index into the output address. RADV diagnostics confirmed a 64-lane subgroup, and DXGI reported equal minimum and maximum wave sizes of 32 on NVIDIA. GPU readback verified all 32,768 addresses × four dwords per variant and workload against the exact binary16 oracle. The raw NVIDIA dependency data retain both large samples of 173.152 µs and 201.824 µs. [Raw AMD pairs](data/timing/radeon/) [Raw NVIDIA pairs](data/timing/nvidia/) [Wave and readback evidence](data/devices.txt)

The CPU check tested 1,086,555 triples and 2,173,110 rounded results across RNE and RTZ. It used an integer-lattice oracle and Berkeley SoftFloat. A finite binary16 product fits exactly in binary32, and the ordered residual reconstructs the exact finite sum on the 2⁻⁴⁸ lattice. The code also checks a comparison-only expression for the direction and presence of that residual. All 28 static DXIL containers validated on Microsoft DXV, covering both host profiles, three instruction forms, both rounding modes and a lane control for each formulation. The eight timed kernels also validated. In VKD3D-Proton's SPIR-V, each timed candidate kernel replaces 64 floating adds and 128 subtracts with magnitude checks and selection work, adding 66 `FAbs`, 64 ordered comparisons and 128 selects. Each timed candidate DXIL grows by 888 bytes. [CPU counts](data/cpu.tsv) [Static DXIL counts](data/static-dxil.tsv) [Timed DXIL hashes](data/timing-dxil.tsv) [SPIR-V counts](data/spirv-ops.tsv) [FastTwoSum reference](https://ogilab.w.waseda.jp/ogita/math/doc/2005_OgRuOi.pdf#page=2)

## Reconstruct the tested sources

Use Git and Python 3.12 or later. Run from this evidence directory. The snapshot script applies the original PR commit `11f4b76bfd87e1c6b56855521bc1007c8aa5037b` to public main commit `c63f5980c2b0a03781ec5b8a0fb6079ca1138ec4`. It checks the PR patch ID and the measured `lower.rs` blob hashes, then adds the synthetic fixtures in two isolated directories. The local measurement reference was replay `a557e21a4f34e14f40a1d75dbaa6e3c96ad8c4b9`. The included patch omits whitespace on blank context lines for text-repository checks. Applying it produces the same candidate blob used in the actual run. [Public base](https://github.com/larpcity/larp/commit/c63f5980c2b0a03781ec5b8a0fb6079ca1138ec4) [Exact author commit](https://github.com/larpcity/larp/pull/4489/commits/11f4b76bfd87e1c6b56855521bc1007c8aa5037b)

```sh
pkg="$PWD"
scratch="$(mktemp -d)"
git clone https://github.com/larpcity/larp.git "$scratch/larp"
git -C "$scratch/larp" fetch origin refs/pull/4489/head
python3 "$pkg/prepare.py" "$scratch/larp" "$scratch/sources"
```

## Repeat the CPU check

On little-endian x86-64 Linux, install a C compiler and GNU Make, then build the pinned reference library. The source snapshots above and this CPU check can be prepared independently. [Pinned Berkeley SoftFloat](https://github.com/ucb-bar/berkeley-softfloat-3/tree/7ba7965422693f5f45b41378481f25916673d3b1)

```sh
git clone https://github.com/ucb-bar/berkeley-softfloat-3.git "$scratch/softfloat"
git -C "$scratch/softfloat" checkout --detach 7ba7965422693f5f45b41378481f25916673d3b1
make -C "$scratch/softfloat/build/Linux-x86_64-GCC" -j2
cc -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror \
    -I "$scratch/softfloat/source/include" "$pkg/cpu/check_ordered.c" \
    "$scratch/softfloat/build/Linux-x86_64-GCC/softfloat.a" -o "$scratch/check_ordered"
python3 "$pkg/cpu/verify.py" "$scratch/check_ordered" > "$scratch/cpu.tsv"
cmp "$scratch/cpu.tsv" "$pkg/data/cpu.tsv"
```

## Emit and verify DXIL

The measured builds used Rust 1.99.1 and the Windows GNU target. On Linux, use a Rust toolchain with the `x86_64-pc-windows-gnu` standard library, an x86-64 MinGW compiler and `jq`. Point `WINE` at the Wine executable you use with your configured prefix. GPU timing expects DXVK and VKD3D-Proton in that prefix. The emission-only tests run without opening a D3D12 device.

```sh
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="${MINGW_CC:-x86_64-w64-mingw32-gcc}"
export CC_x86_64_pc_windows_gnu="$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS:--Clink-arg=-static -Clink-arg=-luuid}"
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
for variant in two-sum ordered; do
    (
        cd "$scratch/sources/src-$variant"
        export CARGO_TARGET_DIR="$scratch/target-$variant"
        cargo +1.99.1 test --locked -p larp-shader --lib --target x86_64-pc-windows-gnu \
            --no-run --message-format=json > "$scratch/build-$variant.jsonl"
    )
    jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .executable!=null)|.executable' \
        "$scratch/build-$variant.jsonl" > "$scratch/exe-$variant.txt"
done

cd "$scratch"
for variant in two-sum ordered; do
    exe="$(cat "exe-$variant.txt")"
    for profile in amd nvidia; do
        unset ORDERED_EMIT_NVIDIA
        wave=64
        if [ "$profile" = nvidia ]; then export ORDERED_EMIT_NVIDIA=1; wave=32; fi
        WAVE64_OUTPUT="static-runs/$variant/$profile" "${WINE:-wine}" "$exe" \
            emit_physical_wave64_half_dxil --ignored --nocapture --test-threads=1
        HALF_TIMING_WAVE="$wave" HALF_TIMING_OUTPUT="timing-runs/$variant/$profile" "${WINE:-wine}" "$exe" \
            emit_packed_timing --ignored --nocapture --test-threads=1
    done
done
python3 "$pkg/static/inspect_dxil.py" static-runs --output static-dxil.tsv --dxc dxc --dxv dxv
cmp static-dxil.tsv "$pkg/data/static-dxil.tsv"
python3 "$pkg/timing/expected.py" "$pkg/cpu" "$scratch/oracle"
```

On native Windows, use the repository's Windows build dependencies and a separate `CARGO_TARGET_DIR` for each source snapshot. The same test names and environment variables work with `cargo +1.99.1 test --locked -p larp-shader --lib TEST -- --ignored --nocapture --test-threads=1` in the staged checkout. Use absolute Windows paths for its output and input directories. The recorded validation used the Microsoft DXC/DXV 1.10.2611.19 command-line tools.

## Repeat the paired GPU run

Use the emitted binaries above. Select the Vulkan ICD for the physical card being measured, such as the installed Radeon or NVIDIA ICD JSON. Set `profile=amd` and `wave=64` for `1002:13c0`, or `profile=nvidia` and `wave=32` for `10de:2d59`. The test checks the stated device ID. The command uses a new output directory and stores raw ticks and readbacks there.

```sh
cd "$scratch"
export HALF_TIMING_WAVE="$wave"
export HALF_TIMING_BASE="timing-runs/two-sum/$profile"
export HALF_TIMING_PATCH="timing-runs/ordered/$profile"
export HALF_TIMING_EXPECTED=oracle HALF_TIMING_OUTPUT="paired-$profile"
export HALF_TIMING_GROUPS="$((32768 / wave))" HALF_TIMING_FIRST=0
export MESA_SHADER_CACHE_DISABLE=true VKD3D_SHADER_CACHE=0
export WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
"${WINE:-wine}" "$(cat exe-two-sum.txt)" time_packed_pairs --ignored --nocapture --test-threads=1
```

Set `VKD3D_SHADER_DUMP_PATH` to a new absolute host directory for a separate diagnostic run and leave it unset for the paired timing. With the two diagnostic dump directories, `timing/inspect_spirv.py` takes the timing emission directory, `--radeon-dump`, `--nvidia-dump` and `--output` and validates the captured operations using SPIRV-Tools. The four stored timing tables can be summarized without a GPU:

```sh
python3 "$pkg/timing/summarize.py" "$pkg/data/timing/radeon" --frequency 100000000
python3 "$pkg/timing/summarize.py" "$pkg/data/timing/nvidia" --frequency 1000000000
```
