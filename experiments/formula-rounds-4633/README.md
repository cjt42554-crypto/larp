# Formula round scheduling comparison

**Retain `ping-join` as the performance candidate and `join` as its
simpler control.** On Radeon, both candidates improved the paired
median in all 16 workload, heap and fixture-order cells of each of the
last two batches. `ping-join` had the larger reduction in 12 of 16
cells in the second batch and 14 of 16 in the different-order
confirmation. The typical advantage over `join` was about half a
percentage point. The NVIDIA changes were small or inconsistent
relative to paired spread. [Matched cells](evidence/join-comparison.tsv) ·
[All workload results](evidence/timing.tsv)

| Radeon batch | Join | Ping-join | Median matched-cell difference |
| --- | ---: | ---: | ---: |
| Six-candidate comparison | −2.468% | −2.971% | −0.522 percentage points |
| Different-order confirmation | −2.034% | −2.851% | −0.572 percentage points |

The first two numeric columns are medians of the 16 cell-level paired
medians against exact PR #4633. The last column is the median of the
cell-level differences. Each candidate ran against its own alternating
incumbent pairs. A CPU build overlapped timing in the six-candidate
batch. The confirmation changed the order of candidates and
configurations and reproduced the Radeon direction. These are GPU
dispatch times on the synthetic shapes. Guest graph structure and
in-title effects remain open. [Candidate medians](evidence/candidate-medians.tsv) ·
[Launch order](evidence/launch-order.tsv)

## Integrity and coverage

The auditor reconciled all 294 launch records with capture directories
and completion markers. The recorded launch windows are disjoint
across the three batches. The 252 windows carrying readbacks contained
1,764 distinct raw files and 5,460 dispatch readbacks. Both arms matched
all **60,553,584** workspace and output words against the synthetic
oracles. This includes 252 mixed-width readbacks and 252 split-width
readbacks. The latter starts at absolute group 1 with width 17, which
exercises a stream whose lane 0 belongs to the preceding group.
[Coverage](evidence/coverage.tsv) · [Readbacks by fixture and arm](evidence/readbacks.tsv)

All 42 archived timing summaries and 42 archived readback summaries
matched independent recomputation. The 84 vkd3d-proton DXIL dumps from
the values launches matched the two stage input hashes for each
configuration. The incumbent hashes match the exact #4633 containers
from the previous replay. The remaining stages have matching input
receipts. Every launch records the same runner binary hash as that
replay. [Physical DXIL hashes](evidence/dxil-submissions.tsv)

The 43,008 recorded A/B pairs produced 42,999 valid pairs. Each accepted
pair has two positive durations and ordered, nonoverlapping
64-bit timestamp intervals. The nine rejected pairs are all on NVIDIA.
The first-batch `wave-scoped` record was reverse `long-g1`, pass 1,
pair 8, in BA order. The incumbent duration was zero ticks and the
candidate duration was 5,568 ticks. The entire pair was excluded from
both arms and from the paired statistics. The table identifies all
rejected pairs and which recorded duration was zero.
[Invalid timestamp pairs](evidence/invalid-timing.tsv)

## Independent rebuild

A fresh build of the published replay ran all 294 stages again.
The readback tables, launch order, patch hashes and 84 DXIL receipts
matched the first experiment byte for byte. All 60,553,584 words
matched again. The clock verifier accepted 43,000 of 43,008 pairs and
discarded eight. This repeat checks the end-to-end replay. Independent
CPU work was active during parts of it.

| Rebuilt comparison | Join | Ping-join |
| --- | ---: | ---: |
| Radeon, six-candidate batch | −2.228% | −2.747% |
| Radeon, reordered batch | −2.276% | −2.925% |
| NVIDIA, six-candidate batch | 0.000% | −0.022% |
| NVIDIA, reordered batch | −0.116% | 0.000% |

[Repeat coverage](repeat/coverage.tsv) · [Pair summaries](repeat/timing.tsv)
· [Aggregate medians](repeat/candidate-medians.tsv)
· [Excluded pairs](repeat/invalid-timing.tsv)
· [Matched controls](repeat/join-comparison.tsv)

## Synchronization review

- **Join.** The original round-entry full fence protects reuse of the
  single shared count. The group snapshots the published unsigned
  maximum in a local `slots` value. All threads therefore make the same
  trailing-barrier decision from `slots`, `i`, `round` and
  `header.w`. A nonterminal round can omit its final post-write
  barrier because the next round starts with an unconditional full
  fence before any operand read, even if every stream has ended. The
  last slot of the last header round keeps its full fence. The first
  round still publishes the packed workspace initialization.
- **Ping-join.** Round `r` resets count `r & 1` before the full
  round-entry fence. The previous round can still read only the other
  count. The unconditional entry fence of round `r - 1` has already
  retired all users of the count from round `r - 2`. This holds even
  for consecutive empty rounds. The current full entry fence publishes
  the reset before atomics. The publication barrier after the atomics
  can have group-memory scope because it publishes the shared count.
  The full slot fences still order the typed UAV and private cache
  accesses. The [production follow-up](candidate.patch) corrects the original
  experimental comment to mention the intervening reset.

With `R` header rounds, `S` total operation slots and `N` nonempty
nonterminal rounds, join executes `3R + 2S − N` full-memory group
barriers. Ping-join executes `R + 2S − N` full-memory group barriers
and `R` group-memory publication barriers. Ping-join adds one
32-bit shared count and keeps the original per-thread atomics.

In both patches, the local `slots` bound is uniform after publication.
While `i < slots`, the value `i + 1` is representable as a uint.
The same reasoning applies to `round + 1` while `round < header.w`.
The argument assumes immutable program metadata during a dispatch
and the original group-wide entry conditions. Physical register
usage was outside the capture. [Reviewed patch hashes](evidence/patches.tsv)

## Candidate and controls

[Candidate commit](https://github.com/cjt42554-crypto/larp/commit/eb24bf5227d059fea05000a8cdd17dd0ad2a459a) · [Patch](candidate.patch)
· [PR #4633](https://github.com/larpcity/larp/pull/4633)

The incumbent here is **the replacement from #4633** at
`7e1d96cdc2730726d36e0b8fe446b0eaceb92a73`. All arms use the same
D3D12 runner. Its historical labels `mainline` and `pr` mean this
incumbent and the named experiment respectively. The baseline in this
kit differs from [the earlier mainline comparison](https://github.com/cjt42554-crypto/larp/tree/0a76c1c0ebfe8ce2dffaaea513ff0ad185b9a0c4/experiments/formula-mainline-4633).
Neither measurement compares against the original guest translation.

The first batch isolates narrowing the counter fences (`scoped`), one
atomic per program stream (`stream`), and one per wave (`wave`). The
two wave variants request WaveOps and the candidate does not. In
`stream-join` the next entry fence also serves as the preceding
round's last write fence. In the second batch `join` isolates this
change. The `ping` variants alternate counters. The `rolling` variants
reset a single count after the first slot's read fence and use an
extra rendezvous for empty rounds. Only `ping-join` is in the candidate
patch. No fixture data was taken from a game.

The candidate adds four bytes of group-shared storage. It retains
the original bindings and does not require additional wave features.
It also updates the source regression for counter publication, the
uniform slot limit, the read fence and the terminal write fence.
On the Windows GNU target under GE-Proton11-16 the 15 shader-replacement
tests and the existing native-blob scoping check passed. The two
candidate DXIL containers matched the physical test containers byte
for byte after the comment changes. Cache impact is FULL.

## Reproduce

Use a separate empty directory, a local clone containing the pinned
public revisions, Python 3, Git, tar, ripgrep, DXC/DXV and a MinGW-w64
C++20 compiler. The preparer also verifies the mainline control in
the underlying fixture generator, requiring `bcb9c89b` and
`44b6a8dd`. The checked hashes refer to DXC 1.10
(`1.10.2611.19`). Set `DXC`, `DXV` and `FORMULA_CXX` if those tools
are outside PATH.

```bash
python3 -B replay.py prepare /path/to/work --repo /path/to/larp
```

For the hardware batch set `FORMULA_PREFIX` to a dedicated Wine
prefix with DXVK and VKD3D-Proton and `FORMULA_WINE` to a launcher
that runs the appropriate Wine executable under Xvfb. The launcher
clears the desktop display variables. The observed setup used
GE-Proton11-16 with VKD3D-Proton build `020fc9441762f67+`, Radeon
`1002:13c0` (RADV 26.2.4) and RTX 5060 Laptop `10de:2d59`
(620.73.04). The runner requires these two PCI IDs and both supported
heap sizes on Radeon. Specify `FORMULA_RADEON_ICD` and
`FORMULA_NVIDIA_ICD` for alternate ICD paths. This is a serial
294-process test. It keeps its binary readbacks and logs in the
work directory and verifies the complete run.

```bash
python3 -B replay.py measure /path/to/work
python3 -B audit.py /path/to/work --out /path/to/rechecked
diff -qr /path/to/work/verified /path/to/rechecked
```

The [launch order](evidence/launch-order.tsv) preserves the order
of the original comparison. Timings and rejected-pair counts can vary
across runs. The historical tables are derived from the original raw
readbacks, clock samples, DXIL and shader submission receipts.
AI-assisted implementation and analysis.
