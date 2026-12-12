# Warm manifest integration checks for #6171

A clean Git merge of [#5983](https://github.com/larpcity/larp/pull/5983) and [#6194](https://github.com/larpcity/larp/pull/6194) at the [pinned heads](order/pins.txt) gives tree `3b8a0426`. Its library test build fails with exactly [two E0308s](results/errors.tsv). The arena test still encodes a key/name pair and expects a bare name back. The v2 codec stores a key, scope and name, then returns a scope/name pair. This is a future integration issue. Each standalone test suite builds.

The [two-line fixture change](arena-scope.patch) carries the same scope both ways. All 23 manifest tests then pass, retaining both spellings and all four arena values. The separate #5983 + #6192 merge (`8ce8f986`) already has the v2 alias test. Its 22 tests pass unmodified.

## What the switches did

Each cell describes reuse of **one synthetic manifest record** after changing the raw environment, within a single build. "Keep" means the encoded entry can be retrieved and a warm-only lookup with the file present selects `Skip`. "Miss" selects `Normal`. Every row ran on the Windows GNU target under Wine.

| Pinned input | ALIAS_SHARE | ARENA_KEEP | FG_MIDFRAME | KEPT_MIPS_MB | Entry tests | With disk probe |
| --- | --- | --- | --- | --- | ---: | ---: |
| Main `35746f06` | Miss | Miss | Miss | Miss | 17 | 18 |
| #6192 `4b92c07c` | Keep | Miss | Miss | Miss | 17 | 18 |
| #6194 `2c455cca` | Miss | Keep | Miss | Miss | 18 | 19 |
| #5928 `5276e1a3` | Miss | Miss | Miss | Miss | 22 | 23 |
| #5926 `4038282a` | Miss | Miss | Miss | Miss | 25 | 26 |
| #5983 `033221e4` | Miss | Miss | Miss | Miss | 23 | 24 |
| Alias delta on arena, v1 | Keep | Keep | Miss | Miss | 18 | 19 |
| Alias delta on scoped arena, v2 | Keep | Keep | Miss | Miss | 24 | 25 |

All four short names have the `LARP_` prefix. #5926 has one ignored child test invoked by its parent in a fresh process. [Counts and filters](results/tests.tsv) apply only to these selections.

The [entry probe](entry.rs) feeds synthetic `Parts` through the real environment filter, identity, encoder, decoder and warm decision. It checks absent-to-set and value-to-value transitions for 13 names in three spellings. Controls include near matches, a new unclassified name, an independent translation change, a missing file, resident mode, off and verify. All [312 rows](results/entries.tsv) match in the two suites. The v2 [lookup helper](lookup-v2.rs) additionally rejects an incorrect entry scope under a matching header.

## What a miss costs here

The [disk probe](disk.rs) persists one synthetic payload in a scratch directory and reopens a test store using native Windows and Wine layouts. Both layouts ran in Wine. It calls the real `warm_or_make` with a marker at the start of a test closure. The 28 hits skipped that closure and the 68 misses entered it. With the same PSO name and an existing file, `pipeline_in` then passed over the disk hit. All 96 warm-only cases avoided the fake creation callback. A separate resident-style request in each case read the saved payload and passed it to the fake driver. [All 96 cases](results/disk.tsv)

This fixes the name by construction. Live startup, the actual setting consumers, production pipeline description and name derivation, resource pressure, real driver acceptance and elapsed time remain outside this test. See [the runtime paths and limits](routes.md).

## Resolving overlap

#6192 and #6194 touch the same declaration. The [mixed test trees](mixed.py) apply just the #6192 manifest delta to #6194 and to the adjusted v2 trial. They retain the slice, reference iteration and both exclusions. None of the probes proposes changing the other two settings. The [merge analysis](order/README.md) records 69 observations including the overlapping build-script changes and squash ancestry.

## Reproduce

Requires a Git clone containing all [six source pins](results/inputs.tsv), Python 3, Bash, Git supporting `merge-tree --write-tree`, jq, Xvfb, an initialized disposable Wine prefix, and a working offline Rust Windows GNU cross-build with cached locked dependencies. This run used Git 2.53.0, rustc 1.100.1, a static MinGW link with uuid and Wine 11.0 Staging from GE-Proton11-16. Select scratch storage with space for four separate build directories. These scripts create isolated exports. Trial merges can add unreferenced objects to the local Git object store. They leave the checkout, references and index untouched.

Run in this directory. The first three commands need only the bundle and local utilities.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B check.py
bash -n combined.sh

repo=/path/to/larp
export MANIFEST_WINEPREFIX=/path/to/disposable-prefix
export MANIFEST_WINE=/path/to/wine
out=$(mktemp -d)
python3 -B order/probe.py "$repo" order/pins.txt >"$out/merge.tsv"
cmp "$out/merge.tsv" order/merge-evidence.tsv
bash test.sh "$repo" "$out/audit"
bash test.sh "$repo" "$out/integrated" combined-v1 combined-v2
bash combined.sh "$repo" "$out/common"
bash driver.sh "$repo" "$out/all"
python3 -B extract.py "$out" "$out/observed"
python3 -B check.py "$out/observed"
diff -ru results "$out/observed"
```

The [input hashes](results/inputs.tsv) cover the manifest before and after inserting the entry test. [Disk-probe hashes](results/probes.tsv) include the final manifest, visibility of the decision helper, and the added disk test. The result extractor accepts only the two expected compile errors. The independent checker fails on missing combinations, altered classifications, or different callback counts.

AI-assisted. Cache: NONE. Test fixtures and observations only.
