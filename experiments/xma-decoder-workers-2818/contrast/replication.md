# Four-variant XMA replication

Both series contain 384 process rows in 96 four-variant blocks, with 12 blocks per runtime, workload and probe mode. The prescribed sequence and position were present in every cell. Independent arithmetic from each capture matched 2,592 block effects, 720 summaries, 32 coverage rows and 32 design rows per series. Results below compare variants within each block. Percentages are medians of paired percent changes. [First capture](../four/factor.tsv) · [Repeat capture](../repeat/factor.tsv)

## Refill latency

Adding the worker change lowered first and last refill P95 in **12 of 12 blocks in every runtime and workload in both series**, with either decoder (`B − A` and `D − C`). The combined change (`D − A`) had the same direction counts. The result is specific to P95. In the first 16-voice Wine series, `B − A` lowered last P50 in eight of 12 blocks and increased it in four. [First contrasts](../four/analysis/contrasts.tsv) · [Repeat contrasts](../repeat/analysis/contrasts.tsv)

| Runtime and voices | Combined first P95, first → repeat | Combined last P95, first → repeat | Last P95 additive interaction, first → repeat | Last P95 geometric ratio of ratios, first → repeat |
| --- | --- | --- | --- | --- |
| Linux 16 | −53.8% → −54.0% | −52.4% → −53.5% | +29.8 → +33.0 µs | 1.026 → 1.028 |
| Wine 16 | −57.3% → −56.8% | −57.8% → −58.8% | +54.9 → +52.6 µs | 1.054 → 1.040 |
| Linux 96 | −42.7% → −45.3% | −37.7% → −39.0% | −165.3 → −28.6 µs | 0.865 → 0.923 |
| Wine 96 | −47.2% → −49.8% | −38.9% → −38.9% | −115.7 → −101.7 µs | 0.881 → 0.884 |

With two workers, AVX2 lowered last P95 in 12 of 12 blocks in every cell. First P95 was less uniform. Two Linux 16-voice blocks in the repeat went the other way. With one worker, the Linux 96-voice last P95 median reversed from **+2.6%** in the first series, with five lower and seven higher, to **−7.8%** in the repeat, with 10 lower and two higher. Both relative-order strata reversed their median direction. Last P50 in that cell also reversed, from +31.2% to −13.6%. [First Linux 96 one-worker contrast](../four/analysis/contrasts.tsv#L168-L170) · [Repeat Linux 96 one-worker contrast](../repeat/analysis/contrasts.tsv#L168-L170)

The additive interaction is `(D − C) − (B − A)`. A positive last-P95 value means a smaller absolute reduction from the worker change with AVX2. Every 16-voice result was positive, 12 of 12 in each runtime and series. The 96-voice medians were negative. Linux had 11 and eight negative blocks, and Wine had 10 and nine. In the Linux 96 repeat, the `BCAD` and `CDBA` additive medians were positive even though both sequence-level geometric ratios were below one. The ratio `A·D/(B·C)` compares worker multipliers on a relative scale. First-P95 interaction in that same repeat split six negative and six positive. These results are specific to the workload and endpoint. The 16- and 96-voice cases also use different ring depths and tick counts. [First Linux 96 interaction](../four/analysis/contrasts.tsv#L177-L181) · [Repeat Linux 96 interaction](../repeat/analysis/contrasts.tsv#L177-L181)

## CPU, memory and delivery

In the plain runs, adding workers raised median process CPU in every cell and decoder condition, with 10–12 of 12 blocks higher. AVX2 lowered median CPU in both worker conditions in every cell, with nine to 12 blocks lower. The combined Wine 96 result moved from **+5 ms** with five lower, one equal and six higher to **−15 ms** with 10 lower, one equal and one higher. In the first series its median was −15 ms when D preceded A and +40 ms when D followed A. Both order strata were −15 ms on repeat. All 96 Wine plain CPU readings per series were on a 10 ms grid. The combined CPU effect depends on the runtime and run series. [First Wine 96 CPU contrasts](../four/analysis/contrasts.tsv#L554-L556) · [Repeat Wine 96 CPU contrasts](../repeat/analysis/contrasts.tsv#L554-L556)

Plain end-of-phase Wine working set for D versus A was higher in all 12 blocks per workload and series. The paired medians were +70 and +56 KiB for 16 voices and +58 KiB in both 96-voice series. Linux plain medians were also positive with mixed block directions. The Linux 16 refill median changed from +46 to −6 KiB. Resource comparisons retain the probe type because the refill observer allocates its own records. [First resource contrasts](../four/analysis/contrasts.tsv) · [Repeat resource contrasts](../repeat/analysis/contrasts.tsv)

Each series delivered all 27,033,600 requested blocks. The refill runs paired all 13,516,800 accepted blocks per series, including 42,817 tail publications in the first series and 42,916 on repeat. These are balanced synthetic workloads on native Linux and Windows GNU under Wine. The latency endpoint is APU ring publication. Native Windows scheduling, game workloads and playback through a device remain separate measurements. [First coverage](../four/analysis/coverage.tsv) · [Repeat coverage](../repeat/analysis/coverage.tsv)
