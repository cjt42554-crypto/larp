# XMA2 PCM half ties and MXCSR

The `half_down` conversion in `06e452d9` and `4649-preserve-pcm` agrees with the scalar conversion under round-to-nearest-even. The two AVX2 helpers are identical in the supplied source snapshots, and all three snapshots use the same Rust `to_i16`. The earlier `f21a0d60` path converts with `VCVTPS2DQ`, which follows the MXCSR rounding direction and rounds half ties to even in the default mode.

The bias in `half_down` is `0x3effffff`, equal to `0.5 - 2^-25`. The exact sum for the positive half tie is therefore `0.5 + (0.5 - 2^-25) = 1 - 2^-25`. This is midway between `1.0` and its preceding float. Nearest-even and upward rounding produce `1.0`. Downward and toward-zero rounding produce the preceding float, which truncates to zero. The negative case mirrors this behavior. The exact input `v = ±2^-16` is sufficient, because scaling it by `32768` gives exactly `±0.5`.

## Measured results

The standalone probe ran on AMD Ryzen 9 9955HX with Rust 1.100.1, LLVM 23.1.5 and glibc 2.43 on x86-64 Linux. Each mode tested 262,172 input bit patterns. These include 196,608 points covering each signed half tie and its two adjacent floats, every one of the 65,536 signed PCM16 integer values, and 28 edge cases. Adjacency labels are in order of increasing magnitude. The oracle decodes each float's sign, exponent and mantissa and computes the ties-away result with integers. [Full results](results.tsv)

| MXCSR rounding | AVX2 `half_down` errors | AVX2 scalar lowering replay errors | C `roundf` path errors | Integer proposal errors |
| --- | ---: | ---: | ---: | ---: |
| Nearest-even | 0 | 0 | 0 | 0 |
| Downward | 32,767 | 32,767 | 0 | 0 |
| Upward | 32,768 | 32,768 | 0 | 0 |
| Toward zero | 65,535 | 65,535 | 0 | 0 |

All `half_down` errors occur at exact ties. Downward rounding misses the positive ties that can affect the saturated result. Upward rounding misses the negative ties. The positive outermost tie is covered by saturation.

Both compiled Rust scalar functions matched the reference with the default FP environment. The generic x86-64 scalar emitted a call to C `roundf`. The AVX2 scalar emitted the signed bias, `VADDSS` and `VROUNDSS 11`. The non-default probes switch and restore MXCSR within one assembly block, replay the scalar AVX2 instructions, or call the local C library directly. Exceptions are masked and DAZ/FTZ are disabled in the measured modes. Rust code assumes its default floating-point environment. These machine-level observations give no Rust source guarantee under a non-default MXCSR.

## Integer conversion

Clamp the input to `[-1, 1]`, clear NaNs, and let `q = trunc(v * 65536)`. Use an arithmetic right shift on the signed expression `(q - (q > -1 ? -1 : 0)) >> 1`, then saturate with `PACKSSDW`.

For a nonnegative scaled value, its interval is `[q, q + 1)`. On the even interval the result is `q / 2`. On the odd interval the exact tie belongs to the higher result, giving `(q + 1) >> 1`. For negative values the interval is `(q - 1, q]`. Arithmetic `q >> 1` assigns the negative half tie to the farther integer. When `q = 0`, the result is zero on either side. The clamped power-of-two scale is exact when subnormals are preserved. Flushing such tiny inputs or intermediate values to zero still gives `q = 0`. The positive endpoint produces 32768 before packing and saturates to 32767. The negative endpoint gives -32768.

## Reproduce

From this directory on x86-64 Linux with AVX2 and a Rust 2024 toolchain:

```bash
rustc --edition 2024 -O pcm-rounding.rs -o pcm-rounding
./pcm-rounding > results.tsv
rustc --edition 2024 -O --emit=asm pcm-rounding.rs -o pcm-rounding.s
```

The TSV contains mismatch counts by sample category and the first mismatching bit pattern. Coverage and the direct Rust default-environment result are printed to standard error.
