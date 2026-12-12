# Rebuild and repeat on the same two adapters

I ran [the documented build and capture tools](../README.md) on a new Git archive, assembled the four guest inputs with clang 21.1.8 and built all nine executable roles. The independent replay used CPUs 8–11 on the same Linux host, with an isolated physical-device Wine prefix. It repeated all 14 pairs in the [published order](../pairs.txt), including the five replacements described in [the audit](../AUDIT.md). Both adapters, the fixed inputs and the host software stack are shared across captures.

All 112 timed shader containers and binding descriptions reproduced their original fingerprints. All 672 expected texture readback digests matched. So did the 600 address-program fingerprints and the contents of all 20 address tables, including 183,600 candidate rows. The [new address table digests](evidence/address-digests.tsv) bind the second observation to the identical [raw tables](../evidence/address/). Executable hashes describe each build independently.

## Paired changes between captures

The following table compares the two per-cell median percentage changes after rounding each to the published four decimal places. Each row covers 56 cells. The difference is in percentage points. Neither sample represents a population of graphics cards.

| Adapter | Groups | Median absolute difference | Maximum difference | Opposite signs |
| --- | ---: | ---: | ---: | ---: |
| Radeon | 16,384 | 0.01255 | 1.0607 | 0 |
| NVIDIA | 16,384 | 0.00545 | 0.1966 | 0 |
| Radeon | 4,096 | 0.02525 | 47.7630 | 0 |
| NVIDIA | 4,096 | 0.01040 | 0.6897 | 0 |

For comparisons on these cards, use the 16,384-group rows. On Radeon, the short single-tap `biased` → `plainbits` case at 80×48 moved from +75.4341% to +123.1971%. The [short runs](results/short-biased-regimes.tsv) have two duration bands. Even when per-cell signs agree across acquisitions, individual passes can disagree near zero. On Radeon at 80×48 with four taps and 16,384 groups, the second capture's `insert` → `recip` medians were −0.0065% and +0.0065% in successive passes.

From the bundle root, run `python3 -B tools/verify_rebuild.py` to recalculate the two result sets from the timing records, compare all program and output fingerprints, and print the differences. The [second timing tables](evidence/timing/), [cell medians](results/cells.tsv) and [campaign totals](results/campaign.tsv) preserve the second acquisition separately. Each capture contains 28,672 measured pairs.
