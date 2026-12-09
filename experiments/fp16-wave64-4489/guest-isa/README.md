# Native RDNA2 half-precision fused arithmetic

On the physical AMD `gfx1036` GPU, `V_FMA_F16`, `V_FMAC_F16` and both outputs of `V_PK_FMA_F16` matched the single-rounded FP16 reference for all 3,305 inputs under each of two rounding modes, with subnormals preserved. The results were identical at native wave32 and wave64. This uses HIP-loaded AMDGPU code objects on the host APU and measures the native instructions for the specified modes. [#4184](https://github.com/larpcity/larp/issues/4184) · [#4489](https://github.com/larpcity/larp/pull/4489)

| Reference, preserving subnormals | RNE discrepancies per scalar or packed lane and wave size | RTZ discrepancies per scalar or packed lane and wave size |
| --- | ---: | ---: |
| Exact integer binary16 and Berkeley SoftFloat `f16_mulAdd` | 0 / 3,305 | 0 / 3,305 |
| Fused in binary32 and then narrowed to binary16 | 107 / 3,305 | 126 / 3,305 |

The prior published fixture SHA-256 is `04c40e127216d1c89c7ea36219ad20c49c5c4b371dbe3927ba95126111768638`. It contains 2,927 triples of finite inputs and 378 containing an infinity or NaN. NaNs compare by class and signed zeros compare by their exact bits. For packed FMA, the high lane at row i uses triple `(i + 997) % 3305`, so the two lanes use distinct inputs and each covers the complete fixture. RNE and RTZ with preservation gave 52,880 matching logical results across both hardware wave sizes. [Original fixture and generator](https://github.com/cjt42554-crypto/larp/tree/78934da9ec473c5ae6c1c1d8ac28ea0cb32a07b4/experiments/half-fma-4184) · [Per-mode outcomes](analysis/summary.tsv)

## Witnesses

| Inputs `a * b + c` | Native RNE | Native RTZ |
| --- | ---: | ---: |
| `3e00 * 3c01 + 8001` | `3e01` | `3e01` |
| `3802 * 4100 + 0001` | `3d03` | `3d02` |
| `4450 * 40e0 + 8002` | `4941` | `4941` |
| `3c01 * 3c02 + bc00` | `1a01` | `1a01` |
| `0400 * 1400 + 0000` | `0001` | `0001` |

These values match all four readback streams at both wave sizes. The first three triples are the issue's examples. The last two previously distinguished the native-half DXIL paths on RADV and NVIDIA in the host-side experiment. [Readback rows](analysis/witnesses.tsv) · [Earlier host-side results](https://github.com/cjt42554-crypto/larp/blob/78934da9ec473c5ae6c1c1d8ac28ea0cb32a07b4/experiments/half-fma-4184/results/witnesses.csv)

## Mode evidence

Builds set per-kernel HSA `FLOAT_ROUND_MODE_16_64` to 0 (RNE) or 3 (RTZ), and `FLOAT_DENORM_MODE_16_64` to one of 0 (flush both), 1 (flush output), 2 (flush input) and 3 (keep both). Machine code `.text` matches byte for byte across the eight variants of each wave size. Inspection of the linked ELF files confirms the descriptor bit fields, and `s_getreg_b32` reads `MODE` directly during both instruction and control kernels. In the preservation modes it reported `0x2f0` for RNE and `0x2fc` for RTZ. [AMDHSA descriptor reference](https://llvm.org/docs/AMDGPUUsage.html#code-object-v3-kernel-descriptor) · [Wave32 descriptors](descriptors-wave32.tsv) · [Wave64 descriptors](descriptors-wave64.tsv) · [Linked wave32 instructions](isa-wave32.tsv) · [Linked wave64 instructions](isa-wave64.tsv)

Independent native scalar and packed add and multiply tests establish the effective modes. Adding the exact midpoint `3c01 + 1000` gives `3c02` in RNE and `3c01` in RTZ. Multiplication `0001 * 6400` proves source preservation with normal result `0400`. Multiplication `0400 * 1400` proves result preservation with `0001`. Changing each denorm field alone turned the corresponding result into signed zero in both signs. [Raw controls and readbacks](readbacks/) · [Wave agreement hashes](wave-agreement.tsv)

With result flushing enabled, the observed boundary matches checking tininess after rounding to 11 significant bits with an unbounded exponent. This preserves cases that round up to the minimum normal in that model and flushes the remaining tiny results. For example, `39ff * 0001 + 03ff` and `3a00 * 0001 + 03ff` both narrow to `0400` with subnormals kept, and give `0000` and `0400` respectively in RNE with result flushing. The negative cases mirror these values. The integer model and the SoftFloat tininess-after check agree on this boundary. Across 4,073 distinct original and input-flushed triples including the supplemental cases, SoftFloat and the exact model agreed on the fused result in both rounding modes. [Boundary records](analysis/boundaries.tsv) · [SoftFloat explanation of tininess](https://www.jhauser.us/arithmetic/SoftFloat-3/doc/SoftFloat-FAQ.html)

## Reproduce

The tested GPU is the integrated Radeon graphics device `1002:13c0`, PCI revision `d8`, GC IP 10.3.6, on the Ryzen 9 9955HX. The build used Ubuntu Clang and LLVM 21.1.8, LLVM LLD 23.1.1, GNU binutils 2.46 and Linux 7.0.0-44-generic. The runtime used Ubuntu's `libamdhip64.so.7` and HSA runtime 7.1.0. An ordinary HIP module dispatch used the installed amdgpu driver.

The following commands require an AMDGPU-enabled Clang and GNU-flavor LLD driver, an `amdgcn`-capable LLVM 21 `.so` for optional disassembly, Python 3, and Berkeley SoftFloat checked out at `7ba7965422693f5f45b41378481f25916673d3b1`. Use absolute paths for these tools, the Berkeley SoftFloat checkout and a new `runDir`. [Berkeley SoftFloat](https://github.com/ucb-bar/berkeley-softfloat-3/tree/7ba7965422693f5f45b41378481f25916673d3b1)

    mkdir -p "$runDir"
    python3 generate-cases.py
    make -C "$softfloat/build/Linux-x86_64-GCC"
    cc -std=c11 -O2 -I "$softfloat/source/include" softfloat_direct.c \
      "$softfloat/build/Linux-x86_64-GCC/softfloat.a" -o "$runDir/softfloat-direct"
    for wave in 32 64; do
      python3 build.py "$clang" "$lld" "$runDir/objects-$wave" --wave "$wave"
      python3 verify_objects.py "$runDir/objects-$wave" "$runDir/isa-$wave.tsv" --wave "$wave" \
        > "$runDir/descriptors-$wave.tsv"
      python3 read.py "$runDir/objects-$wave" fma-cases.txt "$runDir/readbacks-$wave"
      python3 boundaries.py "$runDir/objects-$wave" "$runDir/boundaries-$wave.tsv"
      python3 analyze.py "$runDir/readbacks-$wave" fma-cases.txt \
        "$runDir/boundaries-$wave.tsv" "$runDir/softfloat-direct" "$runDir/analysis-$wave"
    done
    diff -rq "$runDir/readbacks-32" "$runDir/readbacks-64"
    cmp "$runDir/boundaries-32.tsv" "$runDir/boundaries-64.tsv"

In the recorded run all 16 wave32-to-wave64 readback and control files, and both boundary files, agreed byte for byte. The package retains one readback set and the hashes for each hardware wave size.
