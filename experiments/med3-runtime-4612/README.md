# Dispatch-varying guest MODE.IEEE for MED3

The compiler tracks GFX10 `HW_REG_MODE.IEEE` as a guest wave-scalar value. `v_med3_f32` uses that bit to choose the IEEE rule, including signaling-NaN operand order and suppression of OMOD when enabled. A live `s_getreg_b32 hwreg(HW_REG_MODE,9,1)` returns the same bit after an explicit write. Shader entry can have an unknown IEEE bit. The compiler reports this for an observable exact read and preserves the existing arithmetic fallback for an unknown mode.

The candidate applies to `d2a832c2823b5bc3e89e78c1a4511b95309e3ef5`. All five production modules are identical to those in `7eeb875d98486c0b72f6d4e9672e6ebfa3fcf280`. The latter also contains in-tree tests in `buffer_tests.rs`. [Candidate patch](candidate.patch.b64) · [Production source fingerprints](data/production-sources.tsv) · [Integrated commit](https://github.com/cjt42554-crypto/larp/commit/7eeb875d98486c0b72f6d4e9672e6ebfa3fcf280)

## Physical execution

Radeon `1002:13c0` with RADV 26.2.4 and GeForce `10de:2d59` with driver 580.178.4 ran the same Windows D3D12 executable under GE-Proton11-16 and VKD3D-Proton `020fc9441762f67+`. Each adapter ran 44 PSOs, 22 each for guest wave32 and wave64. Each PSO stayed bound for 42 different root-constant inputs. Each adapter returned 88,704 arithmetic or control words and 52,416 accompanying raw MODE values across 1,848 dispatches. The two tables matched byte for byte. The readback evaluates the translated guest `s_getreg` in the dispatch that produces the arithmetic result. [Platforms and raw table hash](data/platforms.tsv) · [Per-lane results](data/readback.tsv) · [Integer test oracle](fixtures/score.py)

Coverage includes an SGPR write, a hardware-register bit slice, literal branch arms, loop-carried values, positive and negative signaling NaNs in all three operand slots, and OMOD. The masked cases include partial and empty EXEC, an SGPR assigned before reconvergence, an exact read whose destination escapes the masked branch, and upstream values reaching the write through SCC, a VGPR followed by `v_readfirstlane`, or a vector branch predicate. The partial-EXEC cases leave only the upper half of the wave active when deciding whether the scalar write runs. Each guest width also verifies the refusal of a read at entry, a read after a join with unknown entry state on one arm, and a wider `s_getreg` field. [Test inputs](fixtures/generate_guest.py) · [Production translation and pipeline runner](fixtures/probe.rs) · [Radeon translation diagnostics](data/amd-translation.tsv) · [NVIDIA translation diagnostics](data/nv-translation.tsv)

Microsoft DXV 1.10.2611.19 validated all 132 emitted containers from the physical adapters and emit-only run, plus 234 static controls. Every static container matched the baseline byte for byte. The controls cover 13 operand and modifier forms, three IEEE settings, both guest wave widths and three host profiles. Four Rust unit tests also passed. [Validator results](data/dxv.tsv) · [Static fingerprints](data/static-comparison.tsv) · [IEEE unit tests](data/ieee-unit-tests.txt) · [Register-set unit test](data/register-set-test.txt)

## Control-flow and translation cost

Live runtime MED3 or an exact MODE query requires wave-scalar control. Compute uses the existing wave-wide lowering for lane-mask branches, including branches that affect operands before the MODE write. On a 32-lane host with a guest wave64, this retry can exchange between the two host waves when the group is one guest wave. Graphics preserves prior MED3 lowering if the exact attempt fails. Exact reads still require representable state. The graphics controls retain successful exact translation after a dominating write or uniform branch and check refusal of an exact read that requires wave-wide graphics control. The matrix retained all 28 baseline-supported cases and added 15 translations in each of the two host profiles. [Host max 32](data/graphics/candidate-32.tsv) · [Host max 64](data/graphics/candidate-64.tsv) · [Graphics fixtures](fixtures/graphics/fixtures.py)

These paired wall-clock measurements cover warmed CPU translation on a Ryzen 9 9955HX using Rust 1.99.1 release builds. Each row uses 80 paired batches of 192 translations, alternating which compiler runs first. The 14 unaffected compute comparisons have identical emitted DXIL. Their paired medians ranged from −3.59% to +4.77%. A separate repeated-baseline control ranged from −2.86% to +2.81% across seven comparisons. [Compute timing and hashes](cpu/main/summary.tsv) · [Repeated-baseline control](cpu/aa/summary.tsv) · [Graphics timing and hashes](cpu/graphics/summary.tsv)

| Warm translation case | Max wave 32 median change | Max wave 64 median change | DXIL bytes |
| --- | ---: | ---: | --- |
| SGPR-controlled MED3 | +27.91% | +23.35% | 2,680 → 2,948 |
| Uniform branch merge, compute | +28.18% | | 2,680 → 2,960 |
| Pixel EXEC merge with prior MED3 fallback | +4.88% | +10.36% | Identical per profile |
| Pixel whole-wave reduction with prior MED3 fallback | +39.00% | +37.82% | Identical per profile |
| Pixel whole-wave reduction control | −2.35% | −1.21% | Identical per profile |

The measurement covers compiler cost. The physical results cover synthetic arithmetic and wave control on the specified runtime and adapters.

## Reproduce

Use Bash, Git, Python 3, Rust 1.99.1, Clang 21 or newer with AMDGPU assembly and the corresponding LLVM object tools. From this directory, verify the archived results with `python3 -B audit.py --repo /path/to/larp`. That option requires the integrated commit in the local checkout. Use `sha256sum -c SHA256SUMS` to verify the package.

For a fresh runtime replay use a MinGW-w64 POSIX toolchain, a Rust `x86_64-pc-windows-gnu` target, and an initialized Wine prefix with D3D12 and DXGI. Make a scratch copy of this directory for the replay. Provide the Vulkan ICD for the adapter in use.

```bash
rustup target add --toolchain 1.99.1 x86_64-pc-windows-gnu
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$(command -v x86_64-w64-mingw32-gcc-posix)"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu="$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"
export CXX_x86_64_pc_windows_gnu="$(command -v x86_64-w64-mingw32-g++-posix)"
export AR_x86_64_pc_windows_gnu="$(command -v x86_64-w64-mingw32-ar)"
export MED3_WINE=/path/to/wine
export WINEPREFIX=/path/to/initialized-prefix
export WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'

bash build.sh /path/to/larp build-candidate
bash build.sh /path/to/larp build-baseline baseline
python3 -B fixtures/generate_guest.py guests
exe="$(cat build-candidate/exe.path)"
bash fixtures/run.sh "$exe" guests emit-replay emit
VK_DRIVER_FILES=/path/to/radeon_icd.json bash fixtures/run.sh "$exe" guests amd-replay amd
VK_DRIVER_FILES=/path/to/nvidia_icd.json bash fixtures/run.sh "$exe" guests nvidia-replay nvidia
bash fixtures/static/run.sh "$exe" static-replay
bash fixtures/static/run.sh "$(cat build-baseline/exe.path)" static-baseline
python3 -B audit.py --static static-replay
python3 -B audit.py --static static-baseline
```

Use `MED3_DYNAMIC_PCI` to substitute an adapter PCI ID for a physical run. Use the `--clang`, `--objcopy` and `--objdump` options if the tools have versioned names. To repeat CPU timing, build each variant, assemble the graphics fixtures, and substitute an available CPU affinity number.

```bash
bash cpu/build.sh /path/to/larp baseline
bash cpu/build.sh /path/to/larp fixed
python3 -B fixtures/graphics/fixtures.py
python3 -B cpu/measure.py --cpu 9 --pairs 80 --batch 192 --results cpu-replay
MED3_GRAPHICS_GUEST="$PWD/fixtures/graphics/cases" \
    python3 -B cpu/graphics/measure_graphics.py --cpu 9 --pairs 80 --batch 192 --results graphics-replay
```
