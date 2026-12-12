# One all-even shortfall during the Wine replication

The second series recorded a single 96-voice refill shortfall on the PR head. The first series had none at that load. The affected process used 96 even slots with ring size 4 and requests of 4 blocks. That puts all the decoding on worker 0. The incident occurred in the sixth matched pair with the PR running first. [Timed exception](../replication/check-refill/timed_shortfalls.tsv) · [Per-slot timeline](tick-204.tsv)

## Evidence at tick 204

Each demand tick was scheduled 10,666,666 ns apart. Across this run, the consumer's largest reported dispatch lateness was 155,000 ns. It accepted 114,834 of 115,200 requested blocks.

| Tick, one-based | Accepted / requested | Observation |
| --- | ---: | --- |
| 203 | 384 / 384 | Every slot released four blocks |
| 204 | 18 / 384 | Even slots 20 through 54 inclusive accepted one each. The other 78 received zero |
| 205 | 384 / 384 | All slots accepted four again |

The release records are timestamped only for accepted reads. For each timestamp I took the uniquely nearest nominal tick, requiring the offset to be below a quarter-period. This produced all 300 ticks with full totals at every tick except 204. A missing timestamp in the table means the request accepted no blocks. There is no invented timestamp for those requests.

The first replacement of slot 54 was logged at 2,165,514,900 ns and the next logged publication, slot 56, at 2,179,036,900 ns. The 13.522 ms gap spans the affected demand. The final replacement for each four-block read at tick 203 took 14.0234–14.2098 ms per slot. The [extractor](extract.py) checked these adjacent timestamps across all 115,218 publications and counted accepted records for every tick. The follow-up [checker](check.py) verifies the compact timeline, including the counts and adjacent times in the affected batch. All accepted blocks eventually had matching publications, including 367 in the measurement tail.

The timestamps alone cannot identify a scheduler pause, a wait inside the worker or observer overhead. A gap between publications does not measure audible output.

## Independent confirmation with the same binaries

I reused the exact Windows GNU binaries from the fresh build on the same four allowed logical CPUs. The first group ran eight alternating base/head pairs with the refill observer, then eight plain pairs. The second group reversed the order of the two measurement types. Every process repeated 300 even-only ticks with 96 voices and 4/4 rings.

| Confirmation arm | Fresh processes | Delivered / requested |
| --- | ---: | ---: |
| Plain, base | 16 | 1,843,200 / 1,843,200 |
| Plain, PR | 16 | 1,843,200 / 1,843,200 |
| Refill observer, base | 16 | 1,843,200 / 1,843,200 |
| Refill observer, PR | 16 | 1,843,200 / 1,843,200 |

All 64 runs completed without a shortfall. The original shortfall stays in the report. These runs characterize this host and schedule only. They cannot establish a rate of audible glitches.

[Plain 1](first-plain/summary.tsv) · [Plain 2](second-plain/summary.tsv) · [Refill 1](first-refill/summary.tsv) · [Refill 2](second-refill/summary.tsv) · [Per-run validation hashes](confirmation.tsv)

## Repeat

From the experiment root, follow [the rebuild instructions](../REPLAY.md) for Wine. With the same Wine settings and a fresh measurement folder containing its binaries, run `bash repeat-even.sh /path/to/fresh /path/to/fresh/confirm`. The follow-up script creates the confirmation directory. Its steady-state result can differ across hosts and runs. The raw checker `extract.py` encodes the specific event in this report. Reproducing the workload need not reproduce that event. No raw logs are bundled. Run `python3 -B episode/check.py` to verify the archived numerical records.
