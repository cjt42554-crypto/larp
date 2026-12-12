# Merge submission prefixes at attempted cuts

`plan_bounds` builds a closed prefix to check whether the remaining command lists can be prepared independently. `Prefix::take` currently rebuilds three range unions for every list visited. Each call to the host's `join_ranges` or `join_copy_ranges` extends the input, sorts the complete vector, and scans it into a new output vector. The candidate makes these calls only when the planner attempts a cut. The first attempt takes `sums[..j]` in one pass. Each retry incorporates the lists since the last attempt, including the list whose presence may have blocked the previous cut.

Both patches affect `host/sendprep.rs`. `batch-only.patch` applies to `67b7e005e44c8b204a94263b6de42084613d6dc9`. `batch-over-early-exit.patch` applies on top of the earlier completed-target guard. The two transformations commute. Both retain the host's shared range helpers and operate on the planner's local `Prefix` vectors. [Standalone patch](batch-only.patch) · [Patch over early exit](batch-over-early-exit.patch)

## Why the copy workload costs more

The 48-list fill and copy workloads each contribute 24 read ranges per list. The fills append in ascending address order. Each copy appends its source range and then its destination range. On this fixture, the alternating source/destination sequence makes every newly appended read tail unsorted. A copy whose source meets an in-flight write also adds a destination write, which creates a nonempty address-only union and a nonempty per-owner union. Those two extra outputs account for allocator churn, while the read sorting dominates the additional work.

The diagnostic below uses the real `summary` and planner bodies from the pinned Git object, with a local `Step` fixture matching the fill and copy addresses. It separates summary construction from planning and uses `sort_unstable_by` with the tuple's `Ord` in a separate counting build. Output-vector counts report nonempty requests to `Vec::with_capacity`; allocations caused by growing the input vector are outside that count. Native timings come from the upstream uninstrumented sort. [Counts](reference/counts.tsv) · [Native timings with assertions](reference/native-yes.tsv) · [Native timings without assertions](reference/native-no.tsv)

| Original planner, 48 lists | Read sort comparisons | Nonempty merged outputs |
| --- | ---: | ---: |
| Fill | 27,025 | 47 |
| Copy | 262,161 | 141 |
| Copy with each list's reads preordered | 27,025 | 141 |
| Copy with the same alternating reads and no in-flight write matches | 262,161 | 47 |

All four inputs in the table cut at `[0, 24, 48]`. Preordering the copy reads retains the four writes per list and takes the read comparison count back to the fill count. Removing in-flight write matches retains the large comparison count. The copy timing on native Linux with `-O` and debug assertions shows the same separation. The baseline spends roughly 0.3 ms on the planner after building the summaries. Preordering the reads reduces that to roughly 0.06 ms. The Wine figures from the full host-list harness require their own measurement.

For one accepted cut in `copy48`, the completed-target guard alone still performs 24 joins for each vector. Batching reduces that to one join for each vector and cuts the number of read sort comparisons from 61,686 to 4,838. The four rejected-cut control performs four joins per vector instead of 27. When all reads share one page, the temporary unsorted input can get larger. In the 48-list same-page fill control, the maximum input to a single join grows from 25 to 576 read tuples, while the merged result remains one range. The vectors are local to `plan_bounds`.

## Boundary and prefix checks

At attempt `j`, the prefix represents lists `[0, j)`. The cursor records the end of the previous materialized prefix, so each summary is added once and the complete prefix is available at every check. Interval union is associative. Address-only unions and per-owner unions retain their sort order, range validity filter, and touching-range behavior. Non-carded copy identifiers are visited in list order, so their first-occurrence order is identical.

The tests compare the full boundary vector, every attempted index, and all four observed prefix fields between the upstream planner, the early exit, batching alone, and both changes. Cases cover mixed copy and GPU writes, readbacks, `HostRead`, `Refresh` and `Exact`, owner identity, empty intervals, adjacency, overlapping ranges, repeated non-carded copies, the attempt cap, and acceptance after a rejection. A fixed-seed run compares 2,048 boundary vectors and 7,096 attempted prefixes across the same four variants. Three manual mutations demonstrate that the tests catch discarding the initial prefix, omitting the retry delta, and erasing write-owner identity. [Tests](reference/tests.txt) · [Mutation results](reference/mutations.tsv)

## Reproduce

Use a local Git repository with the pinned revision, Bash, Python 3, and a Rust compiler with Edition 2024 and let chains. Set `PLANNER_CPU` to pin the small diagnostic with `taskset` on Linux. `RUSTC` can point to an explicit toolchain.

```sh
bash reproduce.sh ../larp results
PLANNER_CPU=2 bash reproduce.sh ../larp pinned-results
```

The script uses read-only `git show`, verifies both generated patches, runs the unit and mutation tests, and writes the counting and timing reports. The native timing probe runs 36 iterations per sample, five samples per case, separately with and without debug assertions.
