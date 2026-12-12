# First-lane reads of split compute waves

A guest wave of 64 lanes can span two host waves of 32. Either half can contain the first active lane. This study covers three ways the compiler could return the wrong dword and two ways to avoid communicating every intermediate value.

**Scope.** These are synthetic GFX1036 compute programs, translated by the Rust shader crate and run on two physical adapters through D3D12 on Wine. No title binaries, shader captures, saved data or frame timings were used. Counts describe the selected tests. They do not estimate prevalence or frame-rate effects. This is AI-assisted engineering and testing. The patches change the core shader source digest (`Cache: FULL`). No new end-user switch is needed.

## Review in small pieces

| Change | Code on the fork | What to check |
| --- | --- | --- |
| Active-lane input dependencies | [668db26a](https://github.com/cjt42554-crypto/larp/commit/668db26abff8c8d27f5e179af6ea5f49b93f56f0) | A half write, indexed destination or accumulator can still read the old VGPR. |
| Scalar mask words and per-lane bits | [ed469a36](https://github.com/cjt42554-crypto/larp/commit/ed469a369b7f11f63acd312cc1f626be3a4035aa) | Data sources and predicates can name the same mask. A numeric high word can also supply an address. |
| Floating operands when rebuilding a scalar | [826d9fd6](https://github.com/cjt42554-crypto/larp/commit/826d9fd6da5fcd5edc06a99c857617b85991a3be) | The guarded float cache and the value computed for the whole wave have distinct meanings. Independent of the integer fast path. |
| Full-group leader projection | [54970973](https://github.com/cjt42554-crypto/larp/commit/549709734b9e58258a27aa6dc0adb09f438c3797) | A short pure expression can be evaluated at the logical leader. Other live dwords use alternating shared slots. |
| Defer an integer broadcast | [4c220a10](https://github.com/cjt42554-crypto/larp/commit/4c220a10cb21e4abe5582533f7fe045c5d75a1c2) | If the only observation is one reconstructible terminal store, broadcast the shared difference once. |

The [integrated revision](https://github.com/cjt42554-crypto/larp/tree/2ea9874c28f5a943d460ef10972397e9f5e0f56e) includes both earlier lane-layout fixes. It is based on [13c76577](https://github.com/larpcity/larp/commit/13c765778177491a6a3c258f8d1987c9b680edba), including integer dot products and the optional loop-hoisting pass. The stepwise comparison uses [fbb66d80](https://github.com/larpcity/larp/commit/fbb66d80a6314327a83a0a75c0e8749888cb82b6). See [revision and patch bases](results/commits.tsv) and [file digests and line counts](results/files.tsv). The guarded float patch can be reviewed directly against `updated`. The mask patch builds on `withkept`. Each optimization has its own parent.

## What ran

| Set | Dispatches on the combined revision | Checked dwords | Wrong on the later upstream revision | Wrong after integration |
| --- | ---: | ---: | ---: | ---: |
| 607 machine-code strings, 1,696 shape and wave configurations | 5,554 | 1,516,728 | 304,586 | 0 |
| Explicit and implicit signed-byte dot accumulators | 960 | 337,920 | 25,344 | 0 |
| Guarded floating-point values, explicitly requesting the existing scalar reconstruction path | 1,176 | 75,264 | 32,280 | 0 |

The combined revision returned 1,929,912 correct dwords in 7,690 dispatches across these three studies. Timing replays and dedicated in-place checks are separate. The first upstream row has 27 translation refusals on NVIDIA and 54 on Radeon. It ran 5,392 dispatches and returned 1,495,992 checked dwords. Refusals have no fabricated outputs. The other two comparisons have the same denominator on both sides. The dot-product differences need a first-lane read in these fixtures. This does not establish a defect in the byte products. The guarded experiment drives a private specialization with a synthetic branch, without registering a program hash. The ordinary exchange control passed on both adapters.

The [matched comparisons](results/counts.tsv) matter. Starting from the earlier layout branch (`parent`), the full set has 21,352 wrong words. Active-lane dependencies reduce that count to 3,432. Mask handling removes those errors and the remaining refusals. The two speed changes start from that correct translation (`correct`). Each passes the entire set. Relative to `correct`, 476 DXIL containers change, all on the 32-lane profile. Another 1,220 are identical. Static barrier calls go from 11,936 to 1,969, and total container size falls by 300,144 bytes across the set. See [reach and extremes](results/delta.tsv).

## What got faster

The following are paired GPU time changes for 2,048 groups of 128 threads and 64 dependent reads. Negative is faster. Reported times are separate medians in microseconds. The percentage comes from paired ratios, so the ratio of the displayed times can differ. Both devices use the 32-lane host profile here.

| Generated workload | RTX 5060 Laptop | Radeon integrated |
| --- | --- | --- |
| Integer arithmetic | 44.21 → 11.26 µs, −75.7% | 527.30 → 167.36 µs, −68.5% |
| One load per step | 70.62 → 18.21 µs, −75.2% | 942.06 → 542.00 µs, −42.5% |
| One load every four steps | 43.98 → 15.00 µs, −65.6% | 671.68 → 246.85 µs, −63.5% |
| Scalar-consumer control | 44.18 → 44.18 µs, 0.0% | 524.23 → 524.18 µs, 0.0% |

These kernels deliberately concentrate broadcasts. They do not measure a whole application, host driver compilation or high-level rendering. See [paired single dispatches](results/clock/final-summary.tsv), [the incremental gain over projection](results/clock/transfer-summary.tsv), [eight-dispatch intervals](results/clock/batch-summary.tsv) and [the limits on short chains](results/short/policy-summary.tsv). The final policy trades some opportunities for fewer slow short cases. At 512 groups and 16 mixed steps the incremental result on NVIDIA was +2.4% for one dispatch and −3.7% for eight. See [the boundary analysis](measurement.md#when-the-second-pass-helps). Performance depends on workload and group count.

Native translation of the full set improved by 7.6% in 14 balanced rounds, with individual changes ranging from −17.4% to +6.2%. With neighboring batches the change was −9.3%. Untouched translations deserve separate attention. Across independent builds the 1,220 unchanged programs cost 3.0% more in the first design, 0.46% more in short interleaved batches and 0.006% more with the same executable. The last design cannot measure a code layout difference between binaries. The additional planning on the 256 eligible programs with no terminal fold cost 0.73% in the same-executable comparison. See [independent builds](results/cpu/summary.tsv), [batches](results/cpu/batches-summary.tsv) and [in-process controls](results/cpu/modes-summary.tsv).

## Remaining failures

The combined revision passes 282 Linux tests with 6 ignored in the debug run including integration tests and documentation tests. Its optimized library passes 248 with 5 ignored. Windows GNU tests through Wine give 333 passed, 1 failed, 7 ignored on NVIDIA and 330 passed, 4 failed, 7 ignored on Radeon. All 325 tests shared with `updated` have identical outcomes on their respective devices. An ignored hardware mask test was also run explicitly and passed on each. The common failure is the FMA quotient rounding check. Radeon also fails the all-ones bit count, legacy multiplication signed zero and texture edge tests. No native Windows, WARP or console results are claimed. See [Windows test identities](results/windows-tests.tsv), [focused runs](results/focused.tsv) and [Linux results](results/linux.tsv).

## Inspect or repeat

- [Correctness argument and counterexamples](reasoning.md) describes the permitted domain and its fallback.
- [Measurement protocol and data layout](measurement.md) explains the paired statistics, invalid timestamp policy and independent controls.
- [Reproduction](reproduce.md) includes an offline audit, tree reconstruction and hardware instructions.
- [The data checker](kit/verify.py) reconstructs reference words and every recorded failure. The wrong outputs are dword runs in the `results/observed-*.tsv` files. Successful rows record equality to the expected output digest.
- [The source patches](patches/combined.patch) apply only to their listed bases. Use the combined patch alone on `updated` or use the earlier stack as listed in the revision table.
