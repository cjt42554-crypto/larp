# Stereo XMA refill timing with two workers and AVX2

**Across two acquisitions the combined change lowered both first- and last-block refill P95 in 96 of 96 matched comparisons per endpoint.** With two workers and AVX2, last-block P95 fell by 55.4% to 68.3% relative to the stock single-worker build, using the median paired changes across the eight runtime, load and acquisition combinations.

Holding two workers fixed, AVX2 alone lowered last-block P95 in 81 of 96 pairs. Its paired median fell by 28.2% to 47.5% across the same eight combinations. The first capture also showed a difference between order subsets. On Linux with 96 voices in the [first acquisition](four/analysis/contrasts.tsv), that comparison was −32.1% overall but +3.6% when the AVX2 build ran first and −45.5% when it ran second. On the [independent rebuild](repeat/analysis/contrasts.tsv), these order subsets were −32.2% and −31.8%. Each subset has just six pairs, so the first split gives little basis for attributing a cause to order.

The combined process CPU result depended on load. On Linux at 16 voices the paired median change went from −2.9% to +5.0% on the rebuild. Faster ring publication alone does not establish lower total CPU use.

[All 60 paired comparisons and order splits](contrast/paired.md) · [Methods](contrast/README.md) · [PCM check](pcm/README.md) · [Reproduction](reproduce.md)

## Last-block refill P95

Each cell shows the median within-pair percent change and the number of lower values among 12 matched runs. The combined comparison changes the decoder and worker count. The two-worker comparison holds the worker count fixed to isolate the decoder change. A lower P95 means that the replacement for the last accepted block was published sooner.

| Runtime | Voices | Both vs baseline, first | Both vs baseline, rebuild | AVX2 at two workers, first | AVX2 at two workers, rebuild |
| --- | ---: | ---: | ---: | ---: | ---: |
| Linux | 16 | -60.6% (12/12) | -61.6% (12/12) | -29.2% (10/12) | -28.2% (10/12) |
| Linux | 96 | -56.6% (12/12) | -55.7% (12/12) | -32.1% (9/12) | -32.1% (11/12) |
| Wine | 16 | -65.9% (12/12) | -68.3% (12/12) | -44.2% (9/12) | -47.5% (10/12) |
| Wine | 96 | -61.7% (12/12) | -55.4% (12/12) | -42.5% (11/12) | -37.1% (11/12) |

## What was held fixed

| Arm | Source | Workers | Decoder |
| --- | --- | ---: | --- |
| A | [35746f06](https://github.com/larpcity/larp/commit/35746f06691f80007b0e9f7753aaadeacc196983) | 1 | Stock |
| B | [#2458](https://github.com/larpcity/larp/pull/2458) at `5857cebf` | 2 | Stock |
| C | [#2818](https://github.com/larpcity/larp/pull/2818) at `3c34ea67` | 1 | AVX2 |
| D | Clean merge tree `f4fa1c29` from B and C | 2 | AVX2 |

The four arms use a [226-bit synthetic stereo frame](kit/active-stereo.hex) in a looping packet. Every active voice checks its initial PCM prefix against a reference and checks for distinct nonzero channels. The independent one-voice worker smoke checked 4,096 bytes against a separate decoder invocation and found 1,015 unequal left/right sample pairs in 1,024. These are preflight checks. Delivery is a block count, without a sample-by-sample comparison throughout the timed phase.

Each block contains 64 stereo pairs of 16-bit PCM in 256 bytes. Four blocks cover 256 sample frames, or 5.333333 ms at 48 kHz. The 16-voice case uses a 12-block ring and 400 ticks. The 96-voice case uses a four-block ring and 300 ticks. In each capture the [schedule](factor.py) gives every arm three runs in each position over 12 blocks and balances the relative order of each pair. Each capture has 384 fresh processes, including separate plain CPU and observed publication runs. All 16 executables were rebuilt for the second capture. The non-binary fields of each paired build receipt match.

Across the two captures, the consumer requested **54,067,200 blocks, received 54,067,200 and missed 0**. Each accepted vacancy in the observed runs was matched to its corresponding publication. All tail publications after the timed interval are retained. A separate [64-process counter check](results/dispatch.tsv) recorded 26,880 AVX2 window-overlap calls, 13,440 AVX2 stereo output calls and zero mono calls. Forced-scalar and idle controls recorded zero AVX2 calls. Counting instrumentation was absent from the timed binaries.

- [First acquisition](four/factor.tsv), [paired effects](four/analysis/contrasts.tsv), [coverage](four/analysis/coverage.tsv), [digests](four/factor-inputs.tsv)
- [Independent rebuild](repeat/factor.tsv), [paired effects](repeat/analysis/contrasts.tsv), [coverage](repeat/analysis/coverage.tsv), [digests](repeat/factor-inputs.tsv)

## Scope

Ryzen 9 9955HX, Rust 1.100.1 release, Linux native and Windows GNU via GE-Proton11-16 in Xvfb. The timing starts at an accepted consumer read and ends at publication into the APU output ring. It includes host scheduling and observer overhead. Process CPU includes all workers and the consumer. Wine counters use a 10 ms grid in these captures. The balanced stereo cases use half the nominal tick duration of the [earlier mono study](https://github.com/cjt42554-crypto/larp/tree/05872279d263092944e0ed1ad50d9f09459b2ae2/experiments/xma-decoder-workers-2818). The two designs cannot isolate the effect of channel count alone.

These observations do not cover native Windows, speaker latency, title workloads, #4649 integration or starvation with a one-block consumer.

AI-assisted. Cache: NONE.
