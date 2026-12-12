# Independent refill latency audit for PR 2458

In the first series, the six timed cells contain 216 processes and 108 matched base/head pairs. The two smoke cells add 44 processes and 22 pairs. These measurements compare the audio-only XMA probe at base `0605797f0bc087caba53f2f2488270c45a0731d1` and head `3535caa608a11ef59cd2a14df3d3b118c0566f84`. The Windows GNU build ran under Wine. The probe measures the interval from immediately before an accepted XMA read command through its first and last replacement publication to the APU ring.

## Reproduce the tables

Run from this directory with Python 3.9 or newer. The input may be the included `../measurements` directory or another directory with the same eight `*-refill-*` subdirectories, each containing its `summary.tsv`.

```sh
python3 -B audit.py ../measurements --out reproduced
```

The verifier checks the pinned revisions, settings, complete schedules, AB/BA order, worker counts, resource arithmetic, accepted and paired block counts, dispatch extrema and tail counts. It writes source file hashes and these derived tables.

- Individual run rows preserve the two per-run endpoint quantiles and the observed demand, accepted blocks, missing blocks and post-phase publications. [per_run.tsv](evidence/per_run.tsv)
- Matched rows identify a pair by platform, workload, scenario and round, and give both arms and `head − base` in nanoseconds and percent. [matched_deltas.tsv](evidence/matched_deltas.tsv)
- Scenario rows show medians and ranges of the six matched deltas, with the three AB and three BA pairs also reported separately. Every metric comes from the corresponding per-process nearest-rank quantile. The percentages are medians of paired percentage changes. [latency_by_scenario.tsv](evidence/latency_by_scenario.tsv)
- Coverage rows include delivery, request pairings, tail completions and dispatch summaries by cell, case and arm. A separate table lists timed runs with a shortage or a dispatch at least a nominal period late. [coverage.tsv](evidence/coverage.tsv) · [timed_shortfalls.tsv](evidence/timed_shortfalls.tsv) · [inputs.tsv](evidence/inputs.tsv)

## Balanced slot results

Each row below covers six matched pairs with active slots evenly assigned to the two head workers. A negative value means a lower latency at the head. Ring / batch gives ring depth and requested blocks per tick per voice.

| Runtime | Voices, ring / batch | First P50 | First P95 | Last P50 | Last P95 | Last P95 lower |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Native Linux | 16, 12/4 | −45.7% | −45.6% | −47.0% | −46.0% | 6/6 |
| Windows GNU under Wine | 16, 12/4 | −44.8% | −45.1% | −47.6% | −46.1% | 6/6 |
| Native Linux | 96, 4/4 | −48.2% | −41.3% | −48.5% | −41.1% | 6/6 |
| Windows GNU under Wine | 96, 4/4 | −49.8% | −40.7% | −49.7% | −35.8% | 6/6 |
| Native Linux | 16, 1/1 | +7.7% | −44.1% | +7.7% | −44.1% | 6/6 |
| Windows GNU under Wine | 16, 1/1 | −2.2% | −43.9% | −2.2% | −43.9% | 6/6 |

Balanced P95 fell in both orders for every workload/runtime combination. With 1/1, first and last are the same block and P50 was lower in three of six pairs in each runtime. Even-only and odd-only cases send all voices to one head worker and generally show smaller changes. The Wine 1/1 even-only case had a median P95 change of +5.2%, with two of six pairs lower. AB/BA balancing covers arm order within each scenario. Scenarios themselves ran in the same sequence within each round. [latency_by_scenario.tsv](evidence/latency_by_scenario.tsv)

## Delivery and tail coverage

| Runtime and workload | Requested blocks | Accepted blocks | Missing blocks | Paired requests | Blocks published after final demand phase |
| --- | ---: | ---: | ---: | ---: | ---: |
| Linux 16 voices, 12/4 | 921,600 | 921,600 | 0 | 230,400 | 2,304 |
| Wine 16 voices, 12/4 | 921,600 | 921,600 | 0 | 230,400 | 2,304 |
| Linux 96 voices, 4/4 | 4,147,200 | 4,147,200 | 0 | 1,036,800 | 13,813 |
| Wine 96 voices, 4/4 | 4,147,200 | 4,147,200 | 0 | 1,036,800 | 13,800 |
| Linux 16 voices, 1/1 | 230,400 | 230,392 | 8 | 230,392 | 569 |
| Wine 16 voices, 1/1 | 230,400 | 230,360 | 40 | 230,360 | 568 |

All accepted timed work paired, including 33,358 publications after the demand phases. The timed totals were 10,598,400 requested blocks, 10,598,352 accepted blocks and 2,995,152 paired requests. Latency conditions on an accepted read. The 48 rejected block demands appear in the delivery counts. Each smoke cell verified the over-capacity 3/4 control and the frozen 5/2 control. In the frozen case each arm accepted 10 prefilled blocks across six requests that deliberately had no replacements. [coverage.tsv](evidence/coverage.tsv)

The four timed shortfalls each occurred on one tick in a 1/1 run. They involved eight blocks in Linux balanced head round 2, eight in Wine balanced head round 6, sixteen in Wine even-only base round 3, and sixteen in Wine even-only head round 5. The Wine base run recorded the only first dispatch at least a period late, with 2.999 ms against a 2.667 ms nominal interval. The three head runs had maximum dispatch lateness of 0.080, 1.537 and 0.166 ms respectively. Dispatch lateness measures the start of the slot scan. The per-slot read may happen later, and the synthetic schedule can bunch ticks after a late wake. [timed_shortfalls.tsv](evidence/timed_shortfalls.tsv)

## Independent raw and clock checks

A separate local pass over the 260 compressed logs verified 10,647,328 publication records, 2,997,000 read-command records, worker ownership, ring offsets, accepted-to-replacement ordinals, per-run quantiles and all tail counts. The largest accepted-command gap was about two periods on each affected head slot. On those slots the immediately preceding replacement took 2.842–2.895 ms in Linux balanced round 2, 2.867–2.868 ms in Wine even-only round 5 and 3.160–3.197 ms in Wine balanced round 6. These are observations of the producer path and consumer timing on this probe. The publicly included inputs support the summary-level checks and paired computations.

All 5,323,648 relative publication timestamps and 1,498,484 relative read-command timestamps under Wine lay on a 100 ns grid. Native Linux timestamps commonly fell between those grid points. The grid describes timestamp granularity for these runs. Wine process CPU readings were multiples of 10 ms, and all 22 Wine smoke readings were zero. The short process CPU readings therefore have limited resolution. The latency includes the probe’s clocks, wake and queueing on the host, worker execution and publication, and its endpoint is the in-process APU ring. Windows GNU execution here covers Wine on this Linux host. Native Windows scheduling and device playback remain separate measurements.

## Replication

All figures above describe the first series. The second full pass rechecked 260 compressed records against a fresh build. Its one-block runs had no shortfalls. In the 96-voice all-even Wine cell, one instrumented head process missed 366 blocks in one tick. The accepted blocks were fully paired in every case. [First raw checks](raw_verification.tsv) · [First shortfall detail](shortfall_raw.tsv) · [Second raw checks](../replication/check-raw.tsv) · [Both sets of timed exceptions](../review/evidence/timed-exceptions.tsv) · [Tick-level evidence and additional runs](../episode/README.md)
