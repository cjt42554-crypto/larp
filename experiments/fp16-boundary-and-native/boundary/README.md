# Conditional TwoSum for binary16 FMA

The experiment executes the round-to-odd correction only near a half-precision rounding boundary. It compares the [#4489 replay at a557e21](https://github.com/cjt42554-crypto/larp/commit/a557e21a4f34e14f40a1d75dbaa6e3c96ad8c4b9) with a [single-file patch](branch.patch) to the production GFX10 emitter. All shaders and operands are synthetic. The replay and patched `lower.rs` blobs are `548145ab25b3b4220eba7b26b19cfb12878bccf0` and `552f5f1011ce9f0a3456eb50dcea83594e743ff7`.

On AMD wave64 the conditional calculation reduced median GPU time by **7.47–7.68%** when every wave skipped it. When one eighth of the lanes reached a rounding midpoint on every step, the same shaders took **15.05–15.37%** longer. NVIDIA wave32 had flat paired medians in the first profile and slowed **12.57–20.04%** in the second. The work measures isolated compute dispatches. The input distribution and GPU timing of title shaders remain unmeasured.

## Rounding predicate

For finite half operands the product is exact in binary32. Let `s` be the exact sum rounded to binary32 and `h` a binary16 rounding boundary. Every relevant `h` is exactly representable in binary32. Monotonic rounding and `RN32(h) = h` imply that whenever `s < h` or `s > h`, the exact sum is on the same side of `h`. The narrowing can change only when `s = h`. The residual correction keeps the adjusted value on that side of the half boundary without crossing a different half boundary.

- In nearest-even mode the normal half midpoints have the low thirteen binary32 mantissa bits equal to `0x1000`. Every subnormal half midpoint has thirteen zero low bits. The lowest and highest possible thresholds are 2⁻²⁵ and 65520.
- In toward-zero mode every positive-magnitude decision boundary has thirteen zero low bits. The threshold range is 2⁻²⁴ through 65504.
- The low-bit test conservatively accepts some values in the half-subnormal range. An unsigned range check drops zero, infinities, NaN and finite values outside the decision interval. Nonzero finite intermediates from half operands remain binary32 normal, so zero keeps its sign.
- Scalar scaling by 2, 4 or 0.5 shifts the exponent without rounding a finite intermediate. Applying the inverse power of two to the comparison boundaries preserves the mantissa test. Saturation to [0,1] cannot add a binary16 quantization boundary. At its lower end all inputs already have a known sign. The upper end itself is an RTZ boundary and lies inside a single RNE rounding interval.

The packed operation captures the current DXIL block for each half and uses the join after each conditional residual. This keeps both half results valid at the final pack. The existing scalar write uses its current block after narrowing. [Independent integer and SoftFloat test sources](verify.py) · [DXIL samples and hashes](data/dxil.tsv)

## Accuracy and branch frequency

The CPU suite checks 1,107,255 unique or intentionally repeated input triples. It includes the 1,086,555 inputs from the previous FastTwoSum study and 20,700 additional subnormal and overflow targets. A pinned Berkeley SoftFloat `f16_mulAdd` supplied 2,214,510 unmodified RNE and RTZ comparisons. An independent integer lattice checked 17,716,080 results including all scales and saturation. Both paths agreed in every check, with bitwise equality between the two formulations even when expected NaNs were compared by class. [CPU counts, including exact thresholds caught by the conservative test](data/boundary.tsv) · [Pinned SoftFloat](https://github.com/ucb-bar/berkeley-softfloat-3/tree/7ba7965422693f5f45b41378481f25916673d3b1)

| Synthetic cohort, unmodified | RNE lanes gated | RNE waves of 32 with any hit | RNE waves of 64 with any hit | RTZ lanes gated | RTZ waves of 32 with any hit | RTZ waves of 64 with any hit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000,000 independent full-range half words | 0.109% | 3.4% | 6.7% | 5.231% | 82.3% | 97.0% |
| 24,000 independent normal triples, exponents −5 to +5 | 0.267% | 8.5% | 16.3% | 0.287% | 8.9% | 17.1% |
| 6,144 targeted midpoint triples in corpus order | 63.932% | 100% | 100% | 4.167% | 16.7% | 28.1% |

Each GPU ran 3,305 distinct triples through `v_fma_f16`, `v_fmac_f16` and `v_pk_fma_f16` in both rounding modes. The same inputs also ran through scalar FMA with div:2 and saturation. The wave-control shaders wrote every lane index from 0 to 63 or 0 to 31. Across the two devices, each variant passed 3,172,800 arithmetic checks and 1,903,680 checks of the original upper half of scalar destinations. The complete raw buffers matched bitwise between revisions on each device. [Per-cell summaries](data/readback/) · [Readback hashes](data/readback-hashes.tsv)

## Physical GPU timing

| Device | Operand profile | Packed loop | TwoSum median | Conditional median | Paired change |
| --- | --- | --- | ---: | ---: | ---: |
| AMD RADV wave64 | No midpoint hits | One accumulator | 367.80 µs | 339.58 µs | −7.68% |
| AMD RADV wave64 | No midpoint hits | Four accumulators | 366.80 µs | 339.42 µs | −7.47% |
| AMD RADV wave64 | Mixed midpoint hits | One accumulator | 367.82 µs | 423.18 µs | +15.05% |
| AMD RADV wave64 | Mixed midpoint hits | Four accumulators | 366.84 µs | 423.18 µs | +15.37% |
| RTX 5060 Laptop wave32 | No midpoint hits | One accumulator | 18.21 µs | 18.21 µs | +0.00% |
| RTX 5060 Laptop wave32 | No midpoint hits | Four accumulators | 18.18 µs | 18.18 µs | +0.00% |
| RTX 5060 Laptop wave32 | Mixed midpoint hits | One accumulator | 18.21 µs | 21.86 µs | +20.04% |
| RTX 5060 Laptop wave32 | Mixed midpoint hits | Four accumulators | 18.18 µs | 20.22 µs | +12.57% |

Each run used 32 packed nearest-even FMAs per invocation, 32,768 invocations, 12 warmup pairs, and 48 measured AB/BA pairs. The two runtime operand profiles used identical shaders. All four output DWORDs at each lane address matched the oracle. The NVIDIA no-hit four-accumulator run kept a candidate outlier at 305.82 µs and a separate baseline maximum of 32.67 µs. [Timing samples](data/timing/) · [Actual devices and wave widths](data/devices.txt) · [Calculated lane patterns](data/timing-occupancy.tsv)

The timed candidate adds 64 conditional branches and 4,320–4,324 DXIL bytes. Conditional placement blocks sharing of the loop's repeated product in the emitter. There are 64 static multiply operations in candidate DXIL versus two in the original. All 48 DXIL containers passed Microsoft DXV. VKD3D-Proton's exact captured timing modules retained the 64 branches and all 64 FMad calls on each GPU, translated as 64 SPIR-V Fma calls. The four exact AMD modules reported wave64, including the two candidates with conditional execution masks. Their ACO traces contain 128 conditional EXEC tests per candidate, and their final disassembly sections contain no scalar conditional-branch mnemonics. [SPIR-V counts and hashes](data/spirv.tsv) · [Matched AMD traces](data/radv-trace.tsv)

## Reproduce

Run from a disposable copy of this directory. The CPU test needs Python 3.12 or newer and a standard C compiler. The GPU harness uses Rust 1.99.1, the Windows GNU target, an x86-64 MinGW toolchain and a Wine prefix with VKD3D-Proton and DXVK. Set `HALF_BOUNDARY_WINE` if the selected Wine binary is outside PATH. The replays use the reported physical device IDs and expected waves. The runs recorded here used GE-Proton11-16, RADV 26.2.4 and NVIDIA 580.178.04. [Device and driver records](data/devices.txt)

```sh
git clone https://github.com/ucb-bar/berkeley-softfloat-3.git softfloat
git -C softfloat checkout --detach 7ba7965422693f5f45b41378481f25916673d3b1
make -C softfloat/build/Linux-x86_64-GCC -j2
cc -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror -I softfloat/source/include \
    check_boundary.c softfloat/build/Linux-x86_64-GCC/softfloat.a -o check_boundary
python3 verify.py ./check_boundary > boundary.tsv
cmp boundary.tsv data/boundary.tsv
```

```sh
git clone https://github.com/larpcity/larp.git larp
git -C larp fetch https://github.com/cjt42554-crypto/larp.git refs/heads/verification/rebase-half-4489-c63f598
python3 prepare.py larp src-base
python3 prepare.py larp src-candidate --branch-candidate
git hash-object src-base/crates/larp-shader/src/emit/lower.rs src-candidate/crates/larp-shader/src/emit/lower.rs
rustup target add --toolchain 1.99.1 x86_64-pc-windows-gnu
bash build.sh base
bash build.sh candidate
python3 modifier_cases.py --omod 3 --clamp > half-clamp.txt
python3 timing_inputs.py > timing-occupancy.tsv

export HALF_BOUNDARY_PREFIX=/absolute/path/to/d3d12-wine-prefix
for adapter in radeon nvidia; do
    for variant in base candidate; do
        for scenario in plain half-clamp; do
            bash run.sh emit "$adapter" "$variant" "$scenario"
            bash run.sh readback "$adapter" "$variant" "$scenario"
        done
    done
    for profile in ordinary midpoints; do
        bash run.sh timing "$adapter" "$profile"
    done
    HALF_BOUNDARY_DIAGNOSTIC=1 HALF_BOUNDARY_GROUPS=8 bash run.sh timing "$adapter" ordinary
done
python3 inspect_dxil.py emit --dxc dxc --dxv dxv > dxil.tsv
python3 inspect_spirv.py --radv-trace-table radv-trace.tsv > spirv.tsv
python3 verify_readback.py > readback-hashes.tsv
cmp readback-hashes.tsv data/readback-hashes.tsv
```

Set `HALF_BOUNDARY_ICD` to the installed JSON path if the adapter's ICD resides elsewhere. On another device, driver-specific NaN payloads can change the readback hashes. The harness still compares non-NaNs bit by bit and checks NaNs by class. Use `summarize-timing.py` on a directory containing the two paired TSVs and supply its GPU timestamp frequency (100 MHz for the recorded AMD run and 1 GHz for NVIDIA).

```sh
python3 summarize-timing.py data/timing/radeon/ordinary --frequency 100000000
python3 summarize-timing.py data/timing/nvidia/midpoints --frequency 1000000000
sha256sum -c MANIFEST.sha256
```
