# Warm manifest queue integration review

All five pinned PRs merge individually into main `35746f06691f80007b0e9f7753aaadeacc196983`. Every sequential squash ordering of #5928, #5926 and #5983 hits a conflict at its second step. A separate clean merge, #5983 with #6194, leaves the arena test using the v1 manifest API. The pinned inputs and resulting trees are recorded in [merge-evidence.tsv](merge-evidence.tsv). [Queue #6171](https://github.com/larpcity/larp/issues/6171)

## Ancestry and text conflicts

The three larger PRs have separate topic heads and share the `625696d7` source-identity ancestor and the `6bf24d1f` main ancestor. Their tips each merge `6bf24d1f` as a second parent. Neither tip is an ancestor of another. The #6192 head descends from pinned main, and #6194 merges pinned main as its second parent. Both smaller PRs have independent first-parent histories.

| Pair | Direct head merge | Second sequential squash landing, in either order |
| --- | --- | --- |
| #5928 and #5926 | `manifest.rs` | `manifest.rs`, `larp-gpu/build.rs`, `larp-gpu/tests/pipeline_sources.rs` |
| #5928 and #5983 | Clean, with per-entry v2 | `manifest.rs`, `larp-shader/src/lib.rs`, `larp-shader/tests/sources.rs` |
| #5926 and #5983 | `manifest.rs` | All five files above |
| #6192 and #6194 | `manifest.rs` | `manifest.rs` |

Each pairing of one large and one small PR merges cleanly both directly and in either sequential squash order. `manifest.rs` in the table refers to `crates/larp-gpu/src/pipeline/manifest.rs`. A practical progression for the three larger changes is source identity (#5928), shared translation settings (#5926), then per-entry invalidation (#5983), reconciling each remaining change against the preceding landing. The pinned graph establishes overlap and does not impose this order.

## Reconciliation points

- **Runtime-only settings.** Keep #6192's `RUNTIME_ONLY` slice, `for &knob`, and both `LARP_ALIAS_SHARE` test values. Add #6194's `LARP_ARENA_KEEP` entry and retain its pager, documentation and test changes. The two switches affect resource placement and page retention, respectively. Keeping #6194's fixed array with #6192's iteration pattern can also fail the test's type check. [#6192 manifest](https://github.com/larpcity/larp/blob/4b92c07c467209639a1ffe6aa80d15fd2bcb66fe/crates/larp-gpu/src/pipeline/manifest.rs), [#6194 manifest](https://github.com/larpcity/larp/blob/2c455ccada7851e2b0cd8fd090f9874c0c228eb2/crates/larp-gpu/src/pipeline/manifest.rs)
- **v2 test fixtures.** The clean #5983 + #6194 tree `3b8a0426` has a v2 `encode` accepting `(key, scope, name)`, while the arena test still supplies `(key, name)` and expects a bare decoded name. The #5983 + #6192 tree `8ce8f986` already uses the v2 fixture with both alias settings. The [test-only adaptation](../arena-scope.patch) keeps all arena cases and verifies the stored scope. When resolving #5926 with #5983, adapt #5926's switch/host matrix, source-edit and workspace-version fixtures to v2 too. [#5926 manifest tests](https://github.com/larpcity/larp/blob/4038282aa0e6d59be65000b39a72b619a2ca404e/crates/larp-gpu/src/pipeline/manifest.rs#L1229-L1327)
- **Build inputs.** Preserve sorted Cargo features and the `std::env::vars_os()` scan already present in #5928 and #5983. The #5926 tree uses `std::env::vars()` in the feature scan, which can panic when an unrelated environment value is non-Unicode. All three pinned manifests already include `pipeline/catalog.rs` in the source inventory. [#5926 build](https://github.com/larpcity/larp/blob/4038282aa0e6d59be65000b39a72b619a2ca404e/crates/larp-gpu/build.rs#L56-L83), [#5983 build](https://github.com/larpcity/larp/blob/033221e4deef244b90663011620250c23b8f1e83/crates/larp-gpu/build.rs#L56-L86)
- **Shared settings and version changes.** Keep #5926's shared effective settings digest and its raw environment filter. Retain the setter audit covering `ps_keep_waterfall_enabled` and the regression checks for both shader keys and manifests. Its `feed_lock` preserves dependency and registry data while ignoring workspace package version changes. Keep that behavior and the corresponding test when adapting the v2 source digest. [#5926 source identity](https://github.com/larpcity/larp/blob/4038282aa0e6d59be65000b39a72b619a2ca404e/crates/larp-gpu/src/pipeline/manifest.rs#L576-L668), [setter audit](https://github.com/larpcity/larp/blob/4038282aa0e6d59be65000b39a72b619a2ca404e/crates/larp-gpu/tests/pipeline_sources.rs#L542-L606)
- **Per-entry invalidation.** Use the core `larp_shader::sources()` and the replacement mode as global inputs, together with the reconciled settings and build identity. Preserve #5983's v2 record format and `expected_with` caller, including the per-entry scope for applicable rules, replacements and rectangle support. Restoring `manifest_sources()` or the full replacement identity globally would discard unaffected warm entries when a scoped input changes. Preserve the test covering affected and unaffected entries after the same change. [#5983 lookup](https://github.com/larpcity/larp/blob/033221e4deef244b90663011620250c23b8f1e83/crates/larp-gpu/src/pipeline/manifest.rs#L261-L282), [scope and source digest](https://github.com/larpcity/larp/blob/033221e4deef244b90663011620250c23b8f1e83/crates/larp-gpu/src/pipeline/manifest.rs#L701-L785), [scoped regression](https://github.com/larpcity/larp/blob/033221e4deef244b90663011620250c23b8f1e83/crates/larp-gpu/src/pipeline/manifest.rs#L1237)

## Reproduce

Run from this directory with Python 3 and a Git version supporting `git merge-tree --write-tree`. The local object store must contain the objects for the pins.

```sh
python3 -B probe.py /path/to/larp pins.txt
```

[probe.py](probe.py) produces TSV with ancestry, direct merges and sequential squash attempts. It uses one-parent synthetic commits to model squash ancestry, stops a sequence at its first unresolved merge and reads the clean trees for the fixture checks. Generated objects live in a temporary object store that the script removes. The script disables lazy fetching. The [compilation checks](../README.md) cover the two clean v2 combinations and the explicit combined list.
