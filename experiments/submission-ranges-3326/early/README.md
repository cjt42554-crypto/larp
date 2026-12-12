# Stop planning after the last submission cut

`plan_bounds` calculates a single target for `PARTS = 2`. After accepting a cut, it still calls `Prefix::take` for every remaining candidate boundary. Each call merges the accumulated read and write ranges. The completed-target check skips every subsequent cut, so those merges cannot affect `bounds`. The patch moves that check before `Prefix::take` and exits the loop when all targets are satisfied. It then appends the final boundary as before.

## Reproduce

Run the package with a local `larpcity/larp` Git repository containing revision `67b7e005e44c8b204a94263b6de42084613d6dc9`. It needs Git, Python 3, Bash and Rust 1.88 or newer for Edition 2024 and let chains. To reproduce with CPU pinning on Linux, set `PLANNER_CPU` to an available CPU and install `taskset`.

```sh
bash reproduce.sh ../larp results
PLANNER_CPU=2 bash reproduce.sh ../larp pinned-results
```

`extract.py` reads the source with `git show`. The candidate changes only the completed-target check. Both variants use the upstream cut check and range helpers. Test builds count merges and cut attempts and run the three upstream planner tests against each variant. Release builds time the same functions with the counters compiled out. The script compares the generated patch with the supplied patch and leaves four short TSV reports plus the full generated boundary comparison in the output directory.

## Boundary checks

The deterministic inputs cover empty and single-list submissions, the minimum-weight threshold, accepted cuts, an initial rejection followed by success, a cut accepted on the fourth attempt, a cut at the final available boundary, no cut, and the maximum-attempt limit. They compare both complete boundary vectors and count changes. For the first accepted cut on 12 lists, the return value is `[0, 6, 12]` in both variants and the number of prefix merges falls from 11 to 6. All 1,024 fixed-seed mixed cases match exactly. These cases exercise varied weights, title writes, reads and GPU writes, refresh kinds, overlapping ranges, and `Step::Run` presence.

The mutation checks reject replacing `break` with a return that omits the final boundary and reducing `MAX_TRIES` to one. They fail on the first accepted cut and the initial rejection followed by success, respectively. [Deterministic cases](reference/boundaries.tsv) · [Mixed cases](reference/mixed-boundaries.tsv) · [Mutation checks](reference/mutations.tsv)

## Timing inputs

Each synthetic list has weight 32, 24 read ranges and four write ranges of one 64 KiB watch page apiece. Each range has a one-page gap to keep the ranges separate after merging. The independent lists use disjoint address space. The rejection cases add one `Step::Run` marker or one overlapping title write. All `Summary` values are built before timing. The benchmark alternates A/B and B/A for nine pairs, then reports the median time per planner call for each variant.

The reference run used Rust 1.100.1 at `-O` on one logical CPU of an AMD Ryzen 9 9955HX. The timings measure only `plan_bounds` on synthetic inputs. They illustrate the cost of prefix merges in the planner. [Timing results](reference/timings.tsv)
