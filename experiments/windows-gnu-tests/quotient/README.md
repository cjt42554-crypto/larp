# Normalized quotient CPU test under Windows GNU

On `729e24ee`, the CPU portion of `a6_norm_quotient_nvidia_fma_and_w10_shift_exact` failed at width 3, code 3 on Windows GNU under Wine. The test still has the same CPU calculation at `96932eb17574d36b61036d4cfffe489a0fe99c12`. The source SHA-256 for that revision and the combined verification base `75d6c439` is `fcc49cc34b889ec1897e9f265a1c460352344436207fd583967b29afd593cddd`. [Test source](https://github.com/larpcity/larp/blob/96932eb17574d36b61036d4cfffe489a0fe99c12/crates/larp-shader/src/emit/buffer_tests.rs#L2582-L2598)

| CPU calculation | Binary32 result at width 3, code 3 | Differences from exact FMA across 131,054 codes |
| --- | --- | ---: |
| Exact rational division and exact FMA oracle | `3edb6db7` | 0 |
| Linux default and optimized Rust `mul_add` | `3edb6db7` | 0 |
| Windows GNU default and optimized Rust `mul_add` under Wine | `3edb6db6` | 15,441 |
| Windows GNU with `-Ctarget-feature=+fma` under the same Wine runner | `3edb6db7` | 0 |
| Widened sum, rounded to f32 on both targets | `3edb6db7` | 0 |
| Ordinary f32 multiply followed by f32 add on both targets | `3edb6db7` | 5,608 |

The fixture makes the same reciprocal split and computes the low product as f32. An integer oracle independently evaluates the exact high product plus that low product and rounds once to nearest-even binary32. In the default Windows GNU executable, the link map identifies `libmsvcrt.a(lib64_libmsvcrt_common_a-fmaf.o)`. The executable's own `fmaf` body performs several separate single-precision operations. Enabling the CPU FMA target feature changes the call to `vfmadd213ss`. The bad result therefore comes from the linked Windows GNU implementation. These binaries ran on the same host and Wine version. [MinGW-w64 implementation](https://github.com/mingw-w64/mingw-w64/blob/v11.0.1/mingw-w64-crt/math/fmaf.c) · [Environment and focused test results](evidence/environment.tsv) · [Default Windows GNU counts](evidence/windows-default.tsv)

## Test-only change

The patch evaluates the high product and sum in f64, then converts to f32. The high product is exact in f64 because the code contributes at most 16 significant bits and the high reciprocal contributes at most 24. The exact sum can have up to 56 significant bits in this fixture. A wider intermediate is not a general replacement for a fused operation. Here the integer oracle checks every rounding decision in the bounded loop. [Patch](test-only.patch)

The CPU portion of the pinned test, including its original `nearest` comparison and the w=10 shift check, passes natively with both versions. Under Windows GNU/Wine it fails on the original assertion and passes with the replacement. `buffer_tests.rs` is listed under `aux_sources()`, outside the shader translator cache inputs. The experiment stops before GPU setup and covers only the CPU failure. [Source classification](https://github.com/larpcity/larp/blob/96932eb17574d36b61036d4cfffe489a0fe99c12/crates/larp-shader/src/lib.rs#L131-L143)

## Reproduce

Run the fixture on an x86-64 CPU that supports FMA. Install Rust and its `x86_64-pc-windows-gnu` target, a MinGW-w64 linker and Wine. The script writes to a new directory and uses a private Wine prefix. `RUSTC`, `WIN_GNU_LINKER` and `WINE` select the binaries. The measurements used Rust 1.100.1 and GE-Proton11-16.

```sh
bash reproduce.sh ./norm-results
```

To run the production test's CPU excerpt, fetch the pinned `buffer_tests.rs` above and run `python3 extract-cpu.py buffer_tests.rs > cpu.rs`. Build with `rustc --test --edition 2024 cpu.rs` or add `--target x86_64-pc-windows-gnu` with the same linker and target arguments as the script. Apply `test-only.patch` to the pinned source and extract it again for the comparison.
