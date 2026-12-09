# Fused FP16 arithmetic on physical RDNA2 and LarpCity's wave64 translation

These experiments compare the guest arithmetic, the translated D3D12 shaders and the cost of the proposed correction. The physical GPU was an AMD integrated RDNA2 device, PCI `1002:13c0`, target `gfx1036`. The translated shaders ran via GE-Proton11-16 and RADV Mesa 26.2.4. The measurements use synthetic inputs.

| Source snapshot | Parent | Wave64 result |
| --- | --- | --- |
| [Original PR commit 11f4b76](https://github.com/larpcity/larp/pull/4489/commits/11f4b76bfd87e1c6b56855521bc1007c8aa5037b) | `9135afc8` | All six operation/rounding combinations passed |
| [Clean cherry-pick e250b7d](https://github.com/cjt42554-crypto/larp/commit/e250b7da131b9e05656eef812ea573b579d859ef) | `1243a7b0` | Same seven DXIL containers and GPU readbacks as the original |
| [Clean cherry-pick a557e21](https://github.com/cjt42554-crypto/larp/commit/a557e21a4f34e14f40a1d75dbaa6e3c96ad8c4b9) | `c63f5980` | Same seven DXIL containers and GPU readbacks after the optimizer change in #3883 |

**Guest instruction reference.** On the physical AMD chip, native scalar FMA, scalar FMAC and both packed FMA lanes matched single rounding on every tested input in the denormal-preserving modes: 3,305 input triples × two rounding modes × two hardware wave sizes × four logical result streams = 52,880 comparisons. There were 2,927 all-finite triples and 378 with infinities or NaNs. Expected NaNs are compared by class. Signed zeros are compared by bits. A separate boundary run checks the hardware's input/output flush modes. [Kernel sources, numerical oracle, descriptors and readbacks](guest-isa/README.md)

**Translated execution.** Each patched revision passed 1,692,160 arithmetic comparisons and 846,080 scalar upper-half checks. A 64-thread control returned lane indices 0 through 63. Disassembly declared `WaveSize=64` and the physical driver recorded a fixed 64-lane subgroup for the control and all six test shaders. The original committed GPU test also passed on the exact PR and the first replay. With only the original regression test applied to unpatched `1243a7b0`, it failed on its first named numerical witness, returning `3e02` for an expected `3e01`. [Production emitter fixture and per-revision hashes](larp-wave64/README.md)

The optional unpatched full-wave control completed two RNE scalar cases, each differing on 107 distinct input triples. That device context was lost during a later baseline dispatch. The published complete numerical matrices refer to the three corrected revisions.

**GPU time.** Each synthetic dispatch evaluated 32 packed FMAs per thread for 32,768 threads. Median dispatch time increased from 279.56 to 367.62 µs in a dependency chain, and from 280.20 to 366.64 µs with four independent accumulators. The median paired increases were 31.51% and 30.84% respectively over 48 pairs per shape. The later baseline and corrected commits emitted timing DXIL byte-identical to the respective shaders actually timed. Driver setup, game frame times and scene frequency are outside these measurements. [Paired hardware timestamps, readback checks and comparison](timing/README.md)
