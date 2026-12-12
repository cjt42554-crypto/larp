# CPU translation cost of the first-lane decision

The [release harness](cost.rs) runs the full synthetic `translate_fixture` path, including IR construction, control flow, resource tracking, I/O and emission. It never runs the generated program on a GPU. `Instant` measures elapsed time around a batch of translations and length accumulation. The fixtures, reference output, three validation translations, DXV and file export are outside that interval.

## What changed

- `prior` uses the numeric fix only. A varying read can yield incorrect results here.
- `trial` is the prototype. It can rescan the block for every uniform read before reaching a varying one.
- `cached` is the published candidate. It caches the straight-line check in a `LazyCell` and shares the uniformity result with the emitter.

The [source receipts](results/cost-builds.tsv) match the three lowering variants used for hardware readback. In the `plain` input there are no first-lane reads. The `constant` input copies a scalar on each step. The `varying` input adds a scalar to the per-thread accumulator and reads the first value on every step. The `mixed` input only uses this varying expression for the final step. Each test uses 128 threads and a chain of 1, 16 or 64 steps. Profiles are 32→32, 64→32 and 64→64. These lengths are synthetic and carry no weighting from a production workload.

## Observations

The following rows use 64 steps at guest64 and a host32 profile. Times are medians in microseconds per translation. Percentages are medians of within-block changes. Cell medians and paired percentages therefore need not have the same ratio.

| Input | Prior µs | Trial µs | Cached µs | Cached vs prior | Cached vs trial | Barriers in cached DXIL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Plain | 64.80 | 66.17 | 64.66 | −0.5% | −2.3% | 0 |
| Constant | 123.42 | 152.62 | 133.04 | +7.6% | −13.1% | 0 |
| Varying | 139.38 | 198.70 | 196.92 | +40.9% | −0.9% | 129 |
| Mixed | 123.60 | 187.38 | 145.96 | +17.5% | −21.8% | 3 |

Caching saved time in all 48 paired blocks for the 64-step mixed and constant cases at this profile. The mixed case emitted the same 3,072-byte container in the two corrected arms. A varying read at each step still has to perform the exchange. Its corrected container grew from 3,740 to 6,252 bytes relative to the numeric arm and included entry synchronization plus two barriers per read. The one-step and 16-step varying cases on the same split profile showed +18.2% and +33.7% versus the numeric arm. For the nine plain cells the paired medians ranged from −0.89% to +0.42%. No equivalence margin was tested.

All 108 [exported programs](results/cost-code.tsv) passed DXV during capture. The two corrected arms emitted matching hashes for all 36 jobs. The 18 plain and constant jobs also matched the prior bytecode. `width=0` means that the disassembly had no fixed WaveSize. The counts are static DXIL calls. They provide no GPU timing or driver instruction counts.

## Sampling

Native Linux, Ryzen 9 9955HX, logical CPU 9, Rust 1.100.1 release. The [driver](cost_run.py) runs the six process orders eight times each, alternating the order of the 36 jobs such that each process order appears four times in each direction. One complete block uses three processes. Every title has 48 paired samples, 24 with each relative order. The measured 144 processes contributed 5,184 batches of 96, 32 or 12 calls, totaling 241,920 translations. Separate preflight and warmup processes are excluded. An audio study ran concurrently on other logical CPUs. The system was not isolated from shared frequency, memory and scheduler effects.

[All timed batches](results/cost-runs.tsv) · [Paired summaries](results/cost-summary.tsv) · [Calculator](cost_check.py)

The per-cell summary reports median time per operation, median paired difference and percent, counts in each direction, then separate paired percent medians for candidate-first, candidate-last, forward and reverse job order. The 48 complete blocks are the comparison units. Individual calls within a timed batch were never treated as independent measurements.
