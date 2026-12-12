# Stereo PCM and DSP checks after #2264

[ExzoTikStyle's review](https://github.com/larpcity/larp/pull/4649#pullrequestreview-6311827897) identified two independent questions about [shreezzz's #4649](https://github.com/larpcity/larp/pull/4649). The buffered PCM output changes rounding inside one stereo call. The convolution speedup depends on the length and sparsity of the impulse response, with a small slowdown at 1,024 dense partitions on this host.

## Nine pairs in one call

The signed inputs scale to exactly ±640.5. The PR returned ±640 for the vectorized first eight pairs and ±641 for the ninth. With [the scalar-compatible quantizer](https://github.com/cjt42554-crypto/larp/commit/86471f994acbd0e5bdb2e668bf298663e8b0edc8), all nine gave ±641. [The additional regression](https://github.com/cjt42554-crypto/larp/commit/933322164bee3a409a7911078dffcae398bb9440) requires the scalar result across the same call, and checks six neighboring lengths. Both this fix and the earlier #2818 path pass. The old buffered path fails as expected with AVX2 on Linux and under Wine. Its scalar path passes under QEMU with AVX2 disabled.

[PCM test, numeric rows and standalone run](pcm/README.md) · [Crate tests and scalar results](pcm/evidence/library.tsv) · [Prior APU output comparison](https://github.com/cjt42554-crypto/larp/tree/4c3200b9a17e916e06e969327ecf9bd6c3a125df/experiments/xma-output-rings-4649)

## Convolution against the landed code

The control is main `6bf24d1f`, including [Kisanae's #2264](https://github.com/larpcity/larp/pull/2264). Its DSP inputs are unchanged at `c04fc84d`. The candidate is the original DSP code of `f21a0d60`. Both already use a packed real FFT and AVX2+FMA in the convolution loop. The timed region covers warmed mono 1,024-sample submissions. The activation and history setup are outside it. Each ratio is the median of ten adjacent main time / PR time measurements with balanced launch order. The ranges below span four medians on two physical cores in one Ryzen 9 9955HX, native Linux and Windows GNU under Wine.

| Impulse response | Main / PR | Paired results |
| --- | ---: | --- |
| 1 dense partition | 2.303–2.428× | PR faster in 40/40 pairs |
| 64 dense partitions | 1.254–1.351× | PR faster in 40/40 |
| 257 dense partitions | 0.994–1.013× | Near parity |
| 1,024 dense partitions | 0.957–0.985× | Main faster in 32/40. Each range includes both directions |
| 6,000 dense partitions | 1.041–1.065× | PR faster in 37/40 |
| 257, 1,024 and 6,000 partitions with about 25% zero | 1.241–1.446× | PR faster in 120/120 |

[Full ten-workload matrix and audit](dsp/README.md) includes 400 formal pairs, all outliers, and a separate 70-pair pilot. Each arm passed 16 independent time-domain checks totaling 600,064 samples per target. The worst relative peak and RMS for the PR were 1.404e-6 and 1.601e-6.

## What changed at 1,024 partitions

An additional [within-PR comparison](density/README.md) varies two implementation choices while holding the FFT and gain path fixed. A single-partition loop reduced median dense time on three of four cores in both executable targets. On the other core its Windows GNU results went in the opposite direction. A second contrast varied just the ring traversal at one partition per pass. Every 1,024-dense traversal range spanned parity. This study uses 1,280 new pairs including complete turns through the delay ring. Each arm checked 210,944 real and imaginary components against a reference in the same floating-point order. I would keep this as a diagnostic comparison pending independent hardware results. [Source and run instructions](density/kit/README.md)

## Integration and limits

The [local integration check](integration/README.md) includes the XMA-driven 6,000-partition fixture that the dependency-free benchmark omits. The trial selected the PR's convolution file for the one conflict, retained main's finite-carry check, and added the corrected PCM conversion and nine-pair regression. Its formats and HLE suites reported 91 and 591 passes under Wine. The untouched PR had one unrelated filesystem-specific failure under Wine, documented with the exact test name and the behavior on main.

No upstream merge is implied. Numbers cover synthetic streams, one CPU model and the selected builds. They cannot establish native Windows timing, audible differences or the cost of processing a live mix.

## Verify the tables

Run `bash verify.sh` with Python 3.12 or newer, Bash, GNU coreutils and diff. An optional argument pointing at a local Git repository containing the pinned revisions verifies the DSP source hashes too. The three linked studies include their own rebuild commands. No binaries or title data are included.

AI-assisted. Cache: NONE.
