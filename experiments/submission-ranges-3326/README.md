# Preparing submission groups at candidate cuts

The [submission planner added by #3326](https://github.com/larpcity/larp/pull/3326) can repeatedly sort and reallocate ranges before it attempts the first cut, and continue doing it after the last cut is known. With 48 synthetic lists containing copies, the median time to build the summaries and choose boundaries fell from 324–328 µs to 37 µs in the paired release test. A two-list copy case fell from about 559 ns to 473–474 ns. The smallest cases, deferred work and the memory trade-off are included below.

The [first commit](https://github.com/cjt42554-crypto/larp/commit/ffe084b57597563459b06a21573cb2a73446f6af) stops after the last target. The [follow-up](https://github.com/cjt42554-crypto/larp/commit/80f1aad68e17f09d46f2bdb71d6b377487f1c9d1) batches the ranges, skips unnecessary read unions, and keeps the local vectors for the next attempt. Both commits affect only `crates/larp-gpu/src/host/sendprep.rs`. Use [combined.patch](combined.patch) on `6bf24d1fb2da9621ddd9af4710727e5f2d2781ae`, or [follow-up.patch](follow-up.patch) on `ffe084b5`.

## What changes

1. Each candidate cut still uses its original weight target and retry budget. If the target has been reached, add all the summaries since the previous attempt to the running prefix. No cut consumes any list twice.
2. Sort and compact half-open ranges in the planner's own vectors. Drop empty and reversed intervals. Coalesce touching or overlapping intervals. Preserve the union by owner separately, including owner zero, and preserve the encounter order of non-carded refreshes. Rust's [dedup_by](https://doc.rust-lang.org/std/vec/struct.Vec.html#method.dedup_by) passes the later item first, so the second argument receives the extended endpoint.
3. Prefix reads are queried only against suffix title writes. The suffix shrinks at each retry. If any later attempt can need the read union, the current one needs it too. Skipping reads when the remaining suffix contains no such write is safe. Ownership and write checks continue on every attempt.
4. Append the terminal list count as before. Submission order, locks, shared line storage, cross-queue waits and `is_cut_safe` stay unchanged.

The original `copy48` fixture interleaves source and destination ranges. Re-sorting that growing vector required 262,161 read comparisons in the [instrumented native probe](prefix/reference/counts.tsv). Preordering the reads per list reduced that diagnostic to 27,025 while preserving the writes. The merged-prefix test confirms that the median speedup has an algorithmic explanation. Comparison counts depend on the compiler and input ordering.

## Paired Windows GNU release results

These are the two final runs of the [two-variant benchmark](direct/parts.rs), with 24 pairs per configuration, twelve in each order. CPU affinity was set to one logical CPU at a time on a Ryzen 9 9955HX. Median times are per complete preparation call in microseconds. Each arrow goes from unmodified planner to the combined change. [CPU 11](direct/cpu-11/summary.tsv) · [CPU 29](direct/cpu-29/summary.tsv)

| Synthetic input | CPU 11 | CPU 29 |
| --- | ---: | ---: |
| Two lists with one large copy each | 0.559 → 0.474 | 0.560 → 0.473 |
| Two lists with one large fill each | 0.285 → 0.227 | 0.284 → 0.229 |
| 12 lists with separate fill ranges | 10.569 → 5.064 | 10.606 → 5.007 |
| 48 lists with separate fill ranges | 122.851 → 19.665 | 123.702 → 19.989 |
| 48 lists with interleaved source and destination ranges | 323.619 → 36.716 | 327.514 → 37.335 |
| First cut rejected, second accepted | 11.574 → 4.961 | 11.798 → 5.029 |
| Four rejected attempts | 43.304 → 19.532 | 43.933 → 19.786 |
| Overlapping write in the suffix | 20.121 → 12.753 | 20.486 → 12.920 |

The candidate took less time in all 816 pairs in these two runs. This observation is local to the fixtures, compiler and host. Each timing includes the actual `reaches_min_weight` check, locking and cloning two range sets from a local `Line`, `summary` over real `HostList` objects backed by the repository's mock COM vtable, `plan_bounds`, and dropping the summaries and boundaries. The host list objects and deferred input steps are built in advance. The input ranges are numeric fixtures. The benchmark never sends the synthetic steps to a device. It excludes title list lookup, the outer submission lock, detach, driver work, and frame pacing.

Build and runtime were Rust 1.100.1, x86-64 Windows GNU, the workspace release profile with thin LTO and debug info disabled, and GE-Proton11-16 under Xvfb on Linux. Some runs overlapped other builds or audio tests on separate CPU sets. The benchmark always uses the same executable for both sides of each pair. Absolute times varied between builds. Use within-run pairs when comparing the alternatives.

## Memory and negative controls

There is a temporary memory cost when dense ranges compress well. For 256 lists reading one page with a suffix title write, the measured peak across prefix vectors went from **1,168 to 65,536 bytes**. Without that write, it fell to zero. The two-list copy peak increased from 136 to 224 bytes. The 48-list copy peak fell from 60,896 to 21,504 bytes. These are simultaneous vector payload capacities at merge checkpoints. Allocator metadata, transient reallocation space and process RSS are outside the count. All storage is released at the end of the plan. [Capacity table](local/reference/summary.tsv)

- [Local union checks](local/README.md) compare 4,096 generated inputs, 14,105 attempted boundaries and all 13,647 read unions required by the suffix. An independent bitmap reference checks 512 generated range sets at 2,560 checkpoints. Six deliberate mutations fail, including loss of the owner identity and gaps where two ranges touch.
- [Early exit](early/README.md), [batching](prefix/README.md) and [conditional reads](reads/README.md) retain their own inputs, counter definitions and mutation controls. These trials overlap. Their sample counts should not be added as independent coverage.
- [Four-way selection](select/cpu-29/summary.tsv) compares the original planner, conditional reads, a separate single-summary path and local in-place compaction. The [earlier grouping trial](batch/cpu-29/summary.tsv) also tried batches capped at eight summaries. The [read-union trial](guard/cpu-29/summary.tsv) includes both early and late suffix writes. The two-way release table above is the final comparison. The early directory also retains test-profile runs with debug assertions, apart from the release runs.

## Separate release-test failure

The filtered release suite reproduced an address assertion at `queue.rs:1484` on both the unmodified tree and the planner candidate. Both had two compiled copies of `queue::resume`, one coalesced with `list::allocator_reset`. The assertion had compared two different addresses of the same function. [Rust documents this limitation](https://doc.rust-lang.org/std/ptr/fn.fn_addr_eq.html). [Symbol check](identity/symbols.tsv) · [Test-by-test results](tests.tsv) · [Build identities](builds.tsv)

An [independent commit](https://github.com/cjt42554-crypto/larp/commit/a101305d2da4aff92a529cbb898ea9a86f82663c) compares the [function item types](https://doc.rust-lang.org/reference/types/function-item.html) before pointer erasure. Both table representations use the same declarations, shift and override order. The test checks the ABI of the two lifecycle methods and still calls the real `resume`. It never calls through an untyped address. The [extracted layout harness](identity/verify-layout.py) compares the old and new declarations with placeholder function bodies, inspects 38 slots per layout in Linux and Windows GNU LLVM IR, and rejects [nine mutations](identity/mutations.tsv).

| Release binary | Passed | Failed | Hardware test run separately |
| --- | ---: | ---: | --- |
| Main | 25 | 1 | AMD and NVIDIA passed |
| Planner only | 27 | 1 | AMD and NVIDIA passed |
| Identity test change only | 26 | 0 | AMD and NVIDIA passed |
| Both changes | 28 | 0 | AMD and NVIDIA passed |

The one opt-in test is `queue::tests::suspend_returns_once_the_flights_in_the_air_have_landed`. Each binary ran it separately on RADV 26.2.4 (1002:13c0) and an RTX 5060 Laptop GPU (10de:2d59) through VKD3D-Proton. The fixture exercises the suspend/landing handshake. It does not time the GPU or replay real command lists. [Device receipts](devices.tsv) · [Replay commands](REPLAY.md)

The performance candidate and the table-test fix are independent. Neither changes a shader or pipeline cache input. Cache impact NONE. No game, captured title data or end-to-end FPS measurement. AI-assisted implementation, independent checks and review.
