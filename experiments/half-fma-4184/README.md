# FP16 FMA on two Linux D3D12 adapters

Synthetic GFX10 compute programs passed through LarpCity's emitter at `9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a`, vkd3d-proton and two hardware drivers. The compact round-to-odd fallback matched the single-rounded FP16 FMA reference throughout the corpus on both devices. A parallel residual calculation produced the same answers and showed no repeatable speedup. These measurements cover compute dispatches with default output modifiers. They give no estimate of face-rig frame time. [Upstream issue #4184](https://github.com/larpcity/larp/issues/4184)

## Hardware results

Each cell counts mismatches per 3,305 unique half triples for a scalar instruction or one packed lane. RNE means round to nearest, ties to even. RTZ means round toward zero. The two scalar instructions, both packed lanes and both guest wave settings gave identical counts within each column. NaNs are compared by class and signed zeros bit for bit. The sample deliberately includes rounding boundaries.

| Emitted path | NVIDIA RNE | AMD RNE | NVIDIA RTZ | AMD RTZ |
|---|---:|---:|---:|---:|
| Baseline f32 FMA followed by f16 narrowing | 107 | 107 | 126 | 126 |
| Altroo's compact ordered correction | 0 | 0 | 0 | 0 |
| Parallel residual experiment | 0 | 0 | 0 | 0 |
| Native-half PR #3656 | 803 | 454 | 126 | 126 |

The PR retains the software path for RTZ. For RNE, the observed NVIDIA results matched a fused model that flushes signed half subnormal inputs and outputs. On RADV, the single-instruction outputs matched a separately half-rounded multiply and add. Both models matched all 3,305 results per lane on the respective adapter. These are observations for the drivers and programs below. [Per-instruction counts](results/correctness.csv)

| Half inputs, in hex | Exact fused result | Native NVIDIA | Native RADV | Compact on both |
|---|---:|---:|---:|---:|
| `3c01 * 3c02 + bc00` (normal operands and result) | `1a01` | `1a01` | `1a00` | `1a01` |
| `0400 * 1400 + 0000` (smallest positive half subnormal result) | `0001` | `0000` | `0001` | `0001` |

These two cases were dispatched again in a separate two-input run. [Readbacks](results/witnesses.csv)

## GPU timestamps

One dispatch executes 32 packed two-lane FMAs per thread with 512 groups of 64 threads. The dependent case updates one accumulator 32 times. The independent case interleaves four accumulators eight times each. Each entry is the median of eight burst medians in microseconds. Each burst measures 24 dispatches after eight warmups. Each variant appears in every position twice in a balanced crossover on the same device. The product inputs are shared across the sequence, which lets the two software corrections hoist their exact products. This fixture measures this particular instruction mix.

| Adapter and shape | Baseline | Compact | Parallel |
|---|---:|---:|---:|
| RTX 5060 Laptop, dependent | 16.16 | 18.21 | 18.21 |
| RTX 5060 Laptop, four accumulators | 14.11 | 16.16 | 16.16 |
| Radeon integrated GPU, dependent | 278.59 | 366.34 | 366.50 |
| Radeon integrated GPU, four accumulators | 258.72 | 338.78 | 339.08 |

The RTX dependent baseline burst medians spanned 14.11–16.16 µs. Fractional-percent rankings would exceed the precision of these measurements. Every word of each software timing kernel's 32,768 four-word outputs matched the CPU recurrence. The native AMD chain produced different results from the per-instruction reference, so its measurements are available separately in the raw tables. Guest wave32 and wave64 emitted byte-identical timing DXIL for each adapter, variant and shape. [NVIDIA raw timestamps](results/nvidia-timings.csv) · [AMD raw timestamps](results/amd-timings.csv) · [DXIL sizes, hashes and instruction counts](results/dxil.json)

## Source and setup

- The compact patch is Altroo's published implementation, carried here with attribution. The native patch contains the five shader-crate changes from lixonik's PR at `d16447b6d1e642866e3edc62e46e6db6b4b28c42`. The fixture enables native lowering only after the D3D12 native 16-bit operation feature check succeeds. [Compact patch discussion](https://github.com/larpcity/larp/issues/4184#issuecomment-7536955950) · [Native PR](https://github.com/larpcity/larp/pull/3656)
- The parallel variant computes `r1 = c - (s - p)`, `r2 = p - (s - c)` and uses the sign and zero status of `r1 + r2`. Here `p` is the exact binary32 product of two binary16 values and `s` is the rounded binary32 sum. FastTwoSum makes one arm exact. Monotone rounding gives the other arm the same sign or zero. The ordered comparison retains the original sum for nonfinite cases. The two patches emitted different DXIL at identical byte lengths.
- This machine ran Ubuntu 26.04.1, GE-Proton11-16 (Wine 11.0 Staging), vkd3d-proton `020fc9441762f67+` and Rust 1.99.1 with target `x86_64-pc-windows-gnu`. The adapters were an RTX 5060 Laptop (10de:2d59, driver 580.178.04) and a Radeon iGPU (1002:13c0, RADV RAPHAEL_MENDOCINO, Mesa 26.2.4). Real adapter identity was checked through the D3D12 device LUID. Reported host subgroup widths were 32 on NVIDIA and 32–64 on RADV.

## Reproduce

The source in this directory is the experiment. Each variant builds in its own disposable checkout of the pinned base. The checked-in results contain text only.

1. Run `python3 generate-cases.py` from this directory. The SHA-256 of the generated fixture is `04c40e127216d1c89c7ea36219ad20c49c5c4b371dbe3927ba95126111768638`.
2. For each of `baseline`, `compact`, `parallel`, and `native`, check out the base above and run `python3 prepare_fixture.py <checkout> <variant>`. Build the shader test binary there using `cargo test --locked -p larp-shader --lib --no-run` for a Windows target. A Linux host can cross-build with `--target x86_64-pc-windows-gnu`, MinGW-w64 and the matching Rust target.
3. Run each produced test executable on the desired D3D12 hardware. Set `FMA_EXPECT_VENDOR` to `10de` or `1002`, `FMA_CASES` to the generated file and `FMA_OUTPUT` to a separate directory for the variant. Pass `half_fma_direct_probe --ignored --nocapture --test-threads=1`. With Wine, use paths readable by the Windows executable. Select the vendor's Vulkan ICD before starting Wine and verify the adapter printed by the test.
4. Set `FMA_TIMING_INPUTS` to a directory containing the four output folders named for the variants. Set a fresh `FMA_OUTPUT` and run the baseline executable with `half_fma_interleaved_timings --ignored --nocapture --test-threads=1`. The timing test checks every burst against the prior readback for the same variant.
5. Run `audit_results.py` on the case file and output folders to recalculate mismatch counts. Use `inspect_dxil.py --dxc /path/to/dxc <folders...>` for DXIL inspection. Microsoft's `dxc` v1.10.2611 was used here. `verify_dispatch.py` checks full timing readbacks against one-round arithmetic, or the f32-first model with `--f32-first`.

The offline oracle uses exact integer arithmetic in units of 2⁻⁴⁸. It and both round-to-odd sequences were independently checked against Berkeley SoftFloat on 1,063,155 triples in both modes. For the independent check, build SoftFloat commit `7ba7965422693f5f45b41378481f25916673d3b1` in `build/Linux-x86_64-GCC`, then run the following from this directory with its checkout at `softfloat/`. [CPU validation output](results/softfloat-results.txt) · [Berkeley SoftFloat](https://github.com/ucb-bar/berkeley-softfloat-3)

```sh
cc -std=c11 -Wall -Wextra -Werror -O2 -I softfloat/source/include \
  verify_softfloat.c softfloat/build/Linux-x86_64-GCC/softfloat.a -o verify_softfloat
python3 check_softfloat.py ./verify_softfloat --extra 1000000
```
