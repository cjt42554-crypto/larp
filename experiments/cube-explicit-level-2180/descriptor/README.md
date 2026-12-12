# PR #2180 descriptor-only review

Keep the current descriptor behavior. The evidence supports keeping
dynamic cube LOD and the existing typed null handling. The remaining
question is whether a real sampled cube still requests more mips than
its host resource has on current main. The original one-mip,
four-requested example from corilyn describes a plausible read-only
repair, and this review has a synthetic case for it. Its present-day
call path and descriptor fields remain unconfirmed.

Reviewed main at `6bf24d1fb2da9621ddd9af4710727e5f2d2781ae` and
corilyn's descriptor commit `203963dfa70f12c572f8b3c379b07d60209b25fb`.
Its parent `5e0e5ebfdb29964aa6c5ea1e38deea77bf088a77` is the earlier
cube level-zero shader change. [Descriptor commit](https://github.com/larpcity/larp/commit/203963dfa70f12c572f8b3c379b07d60209b25fb) · [Review](https://github.com/larpcity/larp/pull/2180#pullrequestreview-6311806788)

## Findings

- **Legal cube mips are preserved by the descriptor-only change.**
  In the reported two-level view of resource mips 1 and 2,
  view-relative LOD 1 selects resource mip 2. The distinct
  forced-zero shader change selects mip 1. Main reads the explicit
  LOD operand of `image_sample_l` when emitting `SampleLevel`.
  [Explicit LOD lowering](https://github.com/larpcity/larp/blob/6bf24d1f/crates/larp-shader/src/emit/lower.rs#L17797-L17807)
- **Ordinary out-of-range views already take a typed-null route.**
  The host checks SRV ranges and UAV mip indices before making
  the descriptor. With four physical mips, a cube SRV at first 2
  requesting four levels is refused. The proposal keeps the
  overlapping two levels. A cube SRV starting at mip 4 has no
  overlap, and the proposal substitutes mip 3. A 2D UAV asking
  for mip 4 would also target mip 3 under the proposal, exactly
  where a separate, valid UAV for mip 3 writes. Today the invalid
  UAV's writes are dropped.
  [Range guard](https://github.com/larpcity/larp/blob/6bf24d1f/crates/larp-gpu/src/descriptor/host.rs#L3428-L3471) · [Null creation](https://github.com/larpcity/larp/blob/6bf24d1f/crates/larp-gpu/src/descriptor/host.rs#L4248-L4290)
- **Placed textures already remap known resident mips.**
  When `held > 0`, `texevents::find` remaps first mip, count and
  minimum LOD clamp using the host resource's title-level base.
  It provides the descriptor words both to the materialization
  path and to view-age previews. The two consumers run identical
  format and range checks. With `held=0`, a one-mip texture
  whose view asks for four levels still takes the typed-null
  route. Porting only the old make-event hunk would accept it
  while the unchanged preview records `NoView`.
  [Residency remap](https://github.com/larpcity/larp/blob/6bf24d1f/crates/larp-gpu/src/texevents.rs#L1779-L1828) · [Actual view](https://github.com/larpcity/larp/blob/6bf24d1f/crates/larp-gpu/src/descriptor/host.rs#L3931-L3945) · [Preview](https://github.com/larpcity/larp/blob/6bf24d1f/crates/larp-gpu/src/descriptor/host.rs#L3997-L4009)

If the partial-overlap case is established on main, the smallest
candidate would clip the count of that read-only cube SRV to its
verified overlap and use the same predicate in preview and actual
creation. Fully missing ranges, zero count and write targets would
retain the current null behavior.

## Reproduce

```sh
python3 check_ranges.py /path/to/larp > reproduced.tsv
cmp cases.tsv reproduced.tsv
```

The script reads the pinned sources using `git show` and checks
the expressions it models. It passed 16 named synthetic cases and
1,904 positive mip-range controls. `cases.tsv` shows descriptor
eligibility under the current and proposed rules. The range tuples
are first mip, count and minimum LOD clamp after any residency
remap. The preview column applies the unchanged main check, so
the literal port's placed mismatch is visible. These checks model
the Rust source and exercise only numeric values.
