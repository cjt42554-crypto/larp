# Paired GPU timestamps

The primary captures cover 14 variant pairs on one Radeon and one NVIDIA adapter. The shader uses one or four point taps at a fixed explicit mip level on each of two mip layouts, 80×48 and 96×56. The dispatch sizes are 4,096 and 16,384 groups of 64 threads. Each of the 224 workload cells has two successive passes. A pass records 64 paired timings after 16 warm-up pairs. Order alternates, giving 32 AB and 32 BA pairs per pass with opposite starting orders. The captures supply 28,672 paired durations. A and B are the first and second variants in the pair name, recorded in `signed_ticks` and `hybrid_ticks` respectively. The reported value is the median of `100 × (B/A − 1)` across individual matched durations. Negative values mean B took less time.

The independent calculation reproduced all 224 stored summary rows to their printed precision and independently matched all 672 timed and untimed readback digests. In the harness each digest follows a comparison of every output word against the expected texture values. The per-order medians, two pass medians and medians from contiguous eight-pair blocks describe repeatability within a capture. An additional check takes the median of the geometric B/A ratios from adjacent opposite-order pairs. The repeated observations belong to the same two adapters and are used descriptively. Pair order was fixed within each capture session. The 14 direct within-pair estimates are the basis for comparisons. [Campaign counts](results/campaign.tsv), [capture provenance](AUDIT.md).

### Main comparisons at 16,384 groups

Each entry gives the paired median percentage at 80×48 followed by 96×56.

| Pair (A → B) | Radeon, 1 tap | Radeon, 4 taps | NVIDIA, 1 tap | NVIDIA, 4 taps |
| --- | ---: | ---: | ---: | ---: |
| `narrow` → `imul` | −1.95 / −1.95 | −1.55 / −1.55 | +7.38 / +7.47 | +12.00 / +12.01 |
| `high` → `imul` | −14.70 / −14.69 | −13.67 / −13.68 | −4.38 / −4.39 | −9.08 / −9.09 |
| `signed` → `imul` | −8.93 / −8.95 | −8.17 / −8.17 | +3.23 / +3.31 | −2.01 / −2.01 |
| `biased` → `imul` | +126.09 / +125.85 | +98.45 / +98.07 | +5.61 / +5.79 | +62.76 / +62.80 |
| `biased` → `narrow` | +130.87 / +130.88 | +102.14 / +101.00 | −1.74 / −1.74 | +45.40 / +45.40 |

The sign was stable across passes and across layouts. At 16,384 groups the largest layout shift was 1.16 percentage points. Across both group counts, the largest layout shift among pairs excluding `biased` was 0.55 points. The only eight AB/BA sign reversals were all eight Radeon `insert` → `recip` cells, where either order was within 0.054 points of zero. Among pairs excluding `biased`, the largest AB/BA gap was 0.69 points. [Layout differences](results/layouts.tsv), [order summaries](results/order-by-pair.tsv).

Short one-tap Radeon runs involving `biased` show long streaks in two timing bands. For `biased` → `imul` at 96×56 and 4,096 groups, one pass began with 49 consecutive `biased` durations below 40 µs and the other began with 38 consecutive durations above 40 µs. The two pass medians were +124.76% and +61.38%. The pooled medians of +58.52% at 80×48 and +123.12% at 96×56 are sensitive to the mix of those timing bands. The highest AB/BA gap was 21.61 points in another short Radeon cell, `biased` → `plainbits`, whose two orders both favored `biased`. At 16,384 groups the highest AB/BA gap across all pairs was 0.87 points. The 16,384-group cells provide the more stable effect sizes in this capture.

### Variant definitions

| Variant | Coordinate computation |
| --- | --- |
| `biased` | The pinned production adjustment `u + (1/512) / size` |
| `signed` | Two-product signed exact index and direct center division |
| `high` | Scaled signed product with the emitter's existing high-word helper and direct division |
| `narrow` | Float cell estimate with a scoped 16-bit residual correction and shared reciprocal |
| `imul` | DXIL IMul signed high word, mask-based bit construction and direct division |
| `insert` | DXIL IMul signed high word, Bfi and Ubfe bit construction and direct division |
| `recip` | The `insert` bit construction with a shared reciprocal for bias and center |
| `plainbits` | Shift-and-mask bit construction, DXIL IMul signed high word and shared reciprocal |

The bundle includes source generation and offline verification instructions. [Rerun procedure](README.md), [raw timing tables](evidence/timing/), [all per-workload results](results/cells.tsv), [short Radeon timing bands](results/short-biased-regimes.tsv).
