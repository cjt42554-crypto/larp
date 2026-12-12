# Prefix-local in-place range union

The selected implementation appends valid intervals, sorts them, and coalesces them with `dedup_by`. The callback receives the next element first and the previous retained element second. It extends the retained endpoint for overlaps and touching intervals. The owner-specific pass additionally requires equal owners before merging, preserving owner zero for readbacks. Each pass produces the same canonical sorted union as the corresponding host helper. It operates on the planner's `Prefix` vectors, so the shared `LINE` vectors continue to use the existing helper and capacity lifecycle.

## Differential result

The harness reconstructs three methods from commit `6bf24d1fb2da9621ddd9af4710727e5f2d2781ae` and the release probe inputs. It checks the upstream planner, the batched planner with conditional reads, and the conditional planner with the exact `in-place.rs` method renamed to `take`. It extracts production summary and planning functions and the host range helpers from the pinned Git object.

All 29 tests pass. The three methods agree on 4,096 generated boundary vectors and 14,105 attempted cut indices and writer/owner/non-carded snapshots. All 13,647 needed read snapshots agree. The two conditional methods also agree on the stored reads at attempts where the suffix has no title writes. A separate 64-position bitmap oracle agrees at 2,560 checkpoints across 512 generated sets with sorted, reverse-sorted and shuffled intervals. Explicit checks cover touching ranges, overlapping ranges with a common start, empty and reversed intervals, separate owners with the same addresses, readbacks, and cut retries. [Test output](reference/tests.txt)

Six mutations trigger the expected assertions. Removing the owner check or erasing the owner ID changes an actual cut decision. Using strict overlap in either merge produces noncanonical adjacency. Updating the discarded element loses the longer endpoint, and allowing an empty interval breaks the range invariant. [Mutation results](reference/mutations.tsv)

## Local vector capacity

The counting build records payload capacity at merge checkpoints within `Prefix`. In the host-helper method, the current input and replacement output both count while they coexist. In the selected method, the input buffers persist across the local merges. The figures cover those payloads, including the local owner and non-carded vectors. Allocator overhead and transient storage inside a reallocation are outside this accounting.

| Synthetic case | Upstream peak | Conditional peak | In-place peak | Conditional retained | In-place retained |
| --- | ---: | ---: | ---: | ---: | ---: |
| copy2 | 136 B | 136 B | 224 B | 72 B | 224 B |
| copy48 | 60,896 B | 29,440 B | 21,504 B | 13,056 B | 21,504 B |
| copy48 with four rejected cuts | 34,656 B | 34,656 B | 21,504 B | 14,688 B | 21,504 B |
| 48 lists reading one page, suffix write | 1,168 B | 25,600 B | 16,384 B | 9,216 B | 16,384 B |
| 256 lists reading one page, suffix write | 1,168 B | 114,688 B | 65,536 B | 49,152 B | 65,536 B |

The in-place method eliminates the fresh output vectors in these fixtures. Vector growth rounds up small capacities and keeps the backing allocation until the planner drops the prefix. This increases retained capacity in the rows above and increases the copy2 peak by 88 B. The same-page fill cases without a suffix write use zero prefix read capacity in both conditional methods. [Capacity summary](reference/summary.tsv) · [Per-vector counts](reference/counts.tsv)

## Reproduce

Use a local Git repository containing the pinned revision and the release probe asset directory with `planner-stop.patch`, `add-batching-and-tests.patch`, `conditional-reads.patch`, and `in-place.rs`. The expected SHA-256 of `in-place.rs` is `319734c92fedde1fa8a654f1f4573a1a5f12aeed33e5fd007f13d079a4b970b8`. The script uses Bash, Git, `patch`, Python 3, and Rust with Edition 2024 and let chains. `PLANNER_CPU` optionally pins the probe on Linux.

```sh
bash reproduce.sh ../larp ./release-probe-assets results
PLANNER_CPU=2 bash reproduce.sh ../larp ./release-probe-assets pinned-results
```
