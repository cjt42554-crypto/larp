# Which point samples change, and what exact correction costs

The checked-in point-sampling test fails on a physical Radeon `1002:13c0` with RADV 26.2.4. Its first failure is at width 80, `u=0x3c4c5f92`. The PC gfx1036 `image_sample_l` and an unshifted D3D12 `SampleLevel` read texel 0. The translated offset and an independent HLSL implementation both read texel 1. A texture with the mip encoded in the sample confirms selection of level 0 throughout. The checked-in test ran on `e04f8f0a` and `7d241d31`. [Original replay and raw results](../README.md)

The current adjustment returned the correct texel at **984/984** two-dimensional `n * (1 / dimension)` corners on each GPU. These corners use the form documented for the listed shadow shader. Removing the adjustment sent 939 of the NVIDIA corner pairs to a different texel. Radeon already returned the correct texels at those corners. Moving one or both coordinates just below the n.8 cutoff exposed the Radeon error on either axis. All measurements come from synthetic textures. Screen-space effects in the title remain unmeasured. [Two-dimensional readbacks](atlas/README.md)

A signed integer implementation selects the correct fixed-point cell, then passes its center to the existing sampler. On each GPU, it matched 3,160/3,160 coordinate and mip combinations, 4,365 signed address/offset checks and all 5,904 listed 2-D samples. Separate comparisons cover out-of-range values, truncating samplers and unlisted programs. Its application range is finite normalized coordinates from −10 to 10 with dimensions 1 through 16,384. The implementation requires only 32-bit arithmetic. [Patch, mathematical reference and signed readbacks](portable/README.md)

| Physical GPU | One sample, 262,144 threads | Four samples with min/max, 262,144 threads |
| --- | ---: | ---: |
| Radeon, RADV 26.2.4 | 48.1 → 118.9–119.2 µs | 113.1 → 243.6 µs |
| RTX 5060 Laptop, NVIDIA 620.73.04 | 4.70–4.74 → 4.74 µs | 4.51–4.54 → 6.59–6.62 µs |

The ranges are medians for two source mip shapes, 80×48 and 96×56. Each workload has 128 interleaved A/B pairs with complete output checks. On the four-sample workload the paired median increase was 115.6–115.7% on Radeon and 45.8% on NVIDIA. A second NVIDIA capture gave the same ordering. These are GPU timestamps for synthetic translated guest programs. The full integer version provides a correctness reference for further optimization. [Timing sources, raw ticks and full tables](timing/README.md)

A second implementation uses a floating-point center and checks the integer residual only when the product rounds onto a cutoff. Outside `[0,1]` it uses the full signed calculation. Its 18,360 signed/addressing control readbacks match the integer version on each GPU. With the same guest programs and 1,024 new pairs per device, the conditional version reduced single-sample time on Radeon by 29.4–30.8%. It increased the four-sample time by 10.9–11.1% on Radeon and by 20.7–20.9% for the larger NVIDIA dispatch. [Conditional implementation, source provenance and paired measurements](hybrid/README.md)
