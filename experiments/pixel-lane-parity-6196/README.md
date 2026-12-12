# Keeping the pixel lane parity fixtures live

**The two original pixel programs are byte-stable across [#6196](https://github.com/larpcity/larp/pull/6196), but both fail DXV and both return without writing a color.** The [three-line correction](https://github.com/cjt42554-crypto/larp/commit/49fd172816270c0de100a426fb587221241c870f) fixes the test input and updates two expected lengths and BLAKE3 values. No production shader or cache changes. AI-assisted. Cache: NONE.

## Why the hashes had passed

[build_pixel](https://github.com/larpcity/larp/blob/8a86de912177b9271b9cd854f6706515b9d57d87/crates/larp-shader/tests/perf_parity.rs#L146-L188) exports four float channels to MRT0. The OSG1 row spells `SV_Target` but supplied system value 66. The [signature reader](https://github.com/larpcity/larp/blob/8a86de912177b9271b9cd854f6706515b9d57d87/crates/larp-shader/src/emit/mod.rs#L1549-L1635) maps 66 to coverage and 64 to a color target. With coverage, no color slot took the export. Both original functions reduced to `ret void`. The ordinary parity test compared these bytes successfully.

| Fixture | Original bytes | Corrected bytes | Output writes after correction |
| --- | ---: | ---: | ---: |
| [Wave32 before](evidence/original-ps_w32_lane.ll) / [after](evidence/corrected-ps_w32_lane.ll) | 1,490 | 1,718 | 4 |
| [Wave64 before](evidence/original-ps_w64_lane.ll) / [after](evidence/corrected-ps_w64_lane.ll) | 1,498 | 1,814 | 4 |

DXV rejected the original [wave32](evidence/original-ps_w32_lane.txt) and [wave64](evidence/original-ps_w64_lane.txt) outputs for coverage packing, component type and a missing write. In both corrected listings, all four `storeOutput.f32` value operands depend on the lane index. Both corrected outputs pass DXV. The seven existing compute fixtures and two extra compute controls keep their exact bytes.

## Scope and negative controls

I used the same instrumented harness from `51ad22ea` on the two sides of the IR change, [1598d6cd](https://github.com/larpcity/larp/commit/1598d6cd90e659fe5b4ceccee1791e93993a7c25) and [51ad22ea](https://github.com/larpcity/larp/commit/51ad22eaddbe897953f95523ba9ed7052b0bf22c). I ran it once per input revision and compiler revision. For each input revision all eleven output pairs agreed byte for byte, with the original signature and with the corrected one. [44 outputs](evidence/programs.tsv) include BLAKE3, SHA-256 and validator status. The [collector](capture.py) runs DXV separately on each file, compares actual bytes and records disassembly. The included [patch](target-signature.patch) applies to the upstream test file alone.

[The additional compute test](vcc-diagnostic.rs) uses a compare-generated VCC for its final select. It checks repeated register operands, source-slot order, distinct scalar and vector registers with the same number, multiword aliases, a literal in a three-word instruction and paired LDS operations. The [assembly source](alias.s) and [encoding check](check_encoding.py) cover the base words and two variants with a shared compare. The original [numeric SGPR variant](perf-parity-extra.rs) reached an existing lane-layout assertion during translation on both compiler revisions. It is kept separate from the eleven parity cases, and the numeric-mask problem is independent of this fixture correction.

I also ran the uninstrumented `larp-shader` tests with Rust 1.100.1 on Linux on the fork correction at `49fd1728` and its trial merge with `83dd1af6` (tree `f98b5599`). [Test names](evidence/tests.tsv) give 253 and 254 passes respectively, zero failures and six ignored tests each. The isolated `perf_parity` invocation with ignored tests included passed both tests on both revisions. The default counts are from a fresh target for the correction and a forced source rebuild at the merge. An earlier mixed build directory had picked up an extra ignored diagnostic and was excluded. These checks exercise translation and validation only.

## Recompute

Use Python 3.12+, Git and GNU tar. The second command needs only the archived text. The optional Git check needs all five pinned commits locally. The optional assembly check uses clang 21 with the AMDGPU target.

```bash
set -euo pipefail
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
python3 -B verify.py "$repo"
for mask in original sgpr vcc
do
    python3 -B check_encoding.py --mask "$mask"
done
python3 -B check_encoding.py --mask vcc --emit-rust | cmp - vcc-diagnostic.rs
```

For fresh exports set an absolute path for a new `out` directory, a local Git clone `repo`, and Linux `DXC` and `DXV` binaries. Supply an offline Cargo cache with Windows-independent dependencies available. The scripts use temporary code exports and write only into the chosen capture directories and Cargo build outputs.

```bash
set -euo pipefail
mkdir "$out"
unset PARITY_BODY CARGO_TARGET_DIR
FIX_TARGET=0 python3 -B replay.py "$repo" "$out/original"
FIX_TARGET=1 python3 -B replay.py "$repo" "$out/corrected"
python3 -B capture.py "$DXC" "$DXV" "$out/original" "$out/corrected" "$out/results"
cmp evidence/programs.tsv "$out/results/programs.tsv"
```

Run the following in a clean export of the correction or the trial merge. Use a separate Cargo target for each source tree.

```bash
cargo test --locked --offline -p larp-shader --tests -- --test-threads=2
cargo test --locked --offline -p larp-shader --test perf_parity -- --include-ignored --test-threads=1 --nocapture
```
