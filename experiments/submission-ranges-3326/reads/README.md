# Build prefix reads only for suffix buffer copies

The batched submission planner builds a union of prefix read ranges when it tries a cut. The only consumer of that union is the overlap check against the suffix's `title_writes`. The candidate supplies the same suffix to `Prefix::take` and `is_cut_safe` and builds the read union when any suffix summary contains a title write. It continues building prefix writes, per-owner writes, and non-carded refresh identities at every attempt.

The proof follows the cut index. Each attempted cut has a strictly larger `j`. If `sums[j..]` contains a title write, every earlier attempted suffix also contained that write, so every required read range has been collected. If a suffix contains zero title writes, all later suffixes also contain zero. The overlap check can consume a complete read union whenever it has a candidate title write.

The optional empty-read guard avoids walking the suffix again when the read union is empty. `touches` would return `false` for every write against an empty union, so the guard preserves the cut decision. The smaller patch is the primary candidate. Both patches apply directly to the batched file that includes the retry coverage. [Conditional read patch](conditional-reads.patch) · [Variant with empty-read guard](conditional-reads-empty-guard.patch)

## Allocation check

The counting build records the concurrent payload capacities of the read-join input and output vectors just before the input is replaced. Scope is the prefix read join. The controls with a suffix write preserve the read storage and comparisons.

| Fixture | Read joins, batched → conditional | Peak live read-join capacity, batched → conditional |
| --- | --- | --- |
| Tiny, one long fill per list | 1 → 0 | 80 → 0 B |
| 48 lists with all reads on one page | 1 → 0 | 25,600 → 0 B |
| 256 lists with all reads on one page | 1 → 0 | 114,688 → 0 B |
| 48 shared-page lists with a disjoint suffix title write | 1 → 1 | 25,600 → 25,600 B |
| 48 lists with copies | 1 → 1 | 25,600 → 25,600 B |

The tiny case uses two lists with one `48 * PAGE` fill apiece. Its weight reaches the planner threshold. The shared-page and copy cases use actual fill and copy summaries from the isolated extraction. The separate native timing run alternates forward and reverse variant order. It measures the planner over already prepared summaries with Rust 1.100.1 at `-O`. [Capacity counts](reference/counts.tsv) · [Native diagnostic](reference/native.tsv)

## Boundary checks

All 23 tests pass. The fixed-seed run compares 2,048 full boundary vectors and 7,096 attempts against the batched baseline. At every attempt, the cut index, written union, per-owner union, and non-carded list agree. At the 6,861 attempts with a suffix title write, the complete read union agrees. The cases without a suffix write verify that the union stays empty or retains its last needed state. The hand checks exercise a write in the middle of the suffix, a write disappearing after a rejected cut, old and newly acquired reads on retries, and cross-owner refreshes with zero title writes.

Four mutations trigger their targeted failures. Checking only the last suffix list misses a middle write. Omitting the retry's newly included reads loses a conflict. Applying the same condition to owner ranges loses a cross-owner refresh hazard. Building reads unconditionally fails the allocation-path invariant. [Test output](reference/tests.txt) · [Mutation results](reference/mutations.tsv)

## Reproduce

Use a local Larp repository containing `67b7e005e44c8b204a94263b6de42084613d6dc9`, plus the batched `sendprep.rs` with the retry unit test. The expected source SHA-256 is `8d1c66e8cfd68ce7ab4f7f32016b0444b30f62177fa86c5206e195e4700e47cf`. The script uses Bash, Git, Python 3, and Rust with Edition 2024 and let chains. `PLANNER_CPU` optionally pins the probe to one CPU on Linux.

```sh
bash reproduce.sh ../larp ./batched-sendprep.rs results
PLANNER_CPU=2 bash reproduce.sh ../larp ./batched-sendprep.rs pinned-results
```
