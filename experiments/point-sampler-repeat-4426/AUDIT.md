# Capture provenance and exclusions

The measured program is the synthetic WinGNU library-test fixture. The replay ran on Linux through GE-Proton11-16, with its Wine, DXVK and vkd3d-proton runtime. The recorded DXVK identifier was `v3.2-11-ga541938e36e0587-GE-Proton(dirty)`. The vkd3d-proton log reported application version `3.2.0` and build `020fc9441762f67+ (v3.1-102-g020fc9441-GE-Proton(dirty)+)`. The Radeon Vulkan ICD reported RADV 26.2.4 on PCI `1002:13c0`. The NVIDIA capture used driver 620.73.4 on PCI `10de:2d59`. [Adapter checks](evidence/timing-adapters.tsv).

The Rust toolchain was 1.100.1 with the `x86_64-pc-windows-gnu` target. The Linux DXC identified its `libdxcompiler.so` as `1.10(5607-b6a4228f)(1.10.2611.19)`. Complete package revisions for the provisioned Wine prefix, Windows DXIL DLL, MinGW installation, Vulkan stack and operating system are unavailable. The bundle provides the exact guest encoding, source fingerprints, and fingerprints of the resulting DXIL and binding descriptions to check inputs rebuilt on another machine. Executable fingerprints describe the original capture. [GPU input records](evidence/timing-containers.tsv), [executable fingerprints](evidence/timing-executables.tsv).

## Scoped replacement of five comparisons

An early `reuse16` generator applied two text substitutions across the entire lowering file. Alongside the desired coordinate change, it changed the raw-view `packed_shift` mask from 12 to 16 and the exponent shift in `f64_to_f32_bits` from 20 to 16. The raw-view mask edit reached the timed DXIL and feeds the `rawBufferStore` output address. The audit records mask 16 for the historical `reuse16` container and mask 12 for its paired arm in all five affected pairs, on both adapters and at both tap counts. The `narrow` recipe applies the same 16-bit coordinate formula within the point-coordinate helper. Every primary container is checked for mask 12. [Historical records](evidence/historical-reuse16-audit.tsv), [primary container checks](evidence/timing-containers.tsv).

The primary table combines nine initial pairs using mask 12 with the five separately captured `narrow` pairs. The historical pairs are excluded from the summary and retained as a structural audit. Each comparison uses its own paired dispatches. The later capture used the same host, clock setup and CPU affinity (CPUs 8–11), with another provisioned Wine prefix and the same GE-Proton runtime and DLL overrides. Order of different pairs and their two capture sessions was fixed by the run schedule. [Pair list](pairs.txt), [capture origins](evidence/timing-origins.tsv).

## Short pilot and measurement scope

The earlier 256-group pilot produced a zero-length dispatch interval on NVIDIA in the `reuse16` → `plainbits` run. The second dispatch's start and end timestamps were equal, and the strict harness assertion rejected the capture. The published wide campaign uses 4,096 and 16,384 groups. Its interval rule requires both individual dispatch intervals to be positive and the first dispatch to end by the start of the second one.

GPU timestamp durations bracket each synthetic dispatch and include the executed point-sampling and raw output instructions. Findings describe these inputs, the two measured adapters and the Linux Wine D3D12 translation stack. Game frame rates or native Windows performance would require a separate capture.
