# Legacy multiply selection and shader-cache identity

This experiment checks [#5565 at c49eacc0](https://github.com/larpcity/larp/commit/c49eacc0a87ac759b86f16d808bd4a1ff3fd34f7). Two observations matter when porting this branch.

- [Arithmetic](matrix/README.md). Across 47 authored inputs, AMD RADV returned three negative zeros before the operand rewrite and five with it. The two additional cases disappear when only the translation gate is forced off on that adapter. NVIDIA passed all 47 cases on the three revisions. See the [per-profile counts](matrix/readback-summary.tsv) and [72 individual DXIL fingerprints](matrix/dxil.tsv).
- [Cache identity](cache-results.tsv). The head selects the multiply form with two conditions, wave64 support and AMD under Wine. At a fixed wave ceiling of 64, flipping the second condition changes all eight test shaders. The cache key and the translation-settings component of the warm manifest each stayed equal. An isolated shared cache served the previous form in both directions.

The [candidate commit](https://github.com/cjt42554-crypto/larp/commit/a1b7f885ae16a46ebb9f4c5964c8ad929a44f7e2) factors that selection into one function used by lowering, the shader cache and the manifest. It keeps one identity for the wave32 path, where the selection is always false. It changes no arithmetic. The branch also includes a manifest regression test. The separate [#5294 branch](https://github.com/larpcity/larp/pull/5294) already keys a broader AMD-under-Wine mode in both places. A combined port should use one consistent setting for each distinct lowering mode.

**Cache impact is FULL.** The source files being fingerprinted change. The equivalence checks below compare two profiles within one build at a time.

## Controlled cache experiment

Each row below represents four separate Windows processes, ordered from left to right, with one fresh directory per sequence, executable and adapter. The digits are successive settings of the AMD-under-Wine translator flag, supplied directly to the setter. These are modelled profiles. The selected physical device stays fixed for the whole sequence.

| Wave ceiling and order | Original converter calls | Original payloads served | Fixed converter calls | Fixed payloads served |
| --- | --- | --- | --- | --- |
| 64, 0 → 1 → 1 → 0 | 1, 0, 0, 0 | off, off, off, off | 1, 1, 0, 0 | off, on, on, off |
| 64, 1 → 0 → 0 → 1 | 1, 0, 0, 0 | on, on, on, on | 1, 1, 0, 0 | on, off, off, on |
| 32, 0 → 1 → 1 → 0 | 1, 0, 0, 0 | off, off, off, off | 1, 0, 0, 0 | off, off, off, off |

The [24 recorded outcomes](cache-results.tsv) were identical with the Radeon and NVIDIA host devices. Each host had four wrong payloads across twelve original accesses, zero across twelve corrected accesses. Reverting to the first setting reused the correct entry. The manifest probe checks its translation digest only. A whole manifest has other inputs such as the driver. The experiment does not assume Windows and Wine share a default cache directory.

[The cache test](cache_probe.rs) calls the actual `build()`, `cached()`, encoder, decoder and disk cache with a fixed synthetic key, rule digest and diagnostic flag. Its converter supplies the two DXIL byte strings already emitted for the authored left-negative-constant program. The two profiles in the 32-lane control both expect the same payload. The test never executes a cached shader. [The manifest test](manifest_probe.rs) calls `translation_settings()` under matching flags. The small test hook itself changes the build hash, so each comparison holds its executable constant.

## Reproduction

Use the original and patched `larp-gpu` builds in separate Cargo target directories. The commands below assume Bash, a clone containing the PR commit, Python 3 and the usual Larp Windows build dependencies. First use [the matrix instructions](matrix/README.md) to generate the two DXIL inputs from the head. Set `DXIL_DIR` to that directory.

```sh
set -euo pipefail
kit="$PWD"
rev=c49eacc0a87ac759b86f16d808bd4a1ff3fd34f7
for arm in original fixed; do
    mkdir "$arm"
    git -C "$REPO" archive "$rev" | tar -C "$arm" -xf -
    if [[ "$arm" == fixed ]]; then
        (cd "$arm" && git apply --whitespace=error-all "$kit/profile-cache.patch")
    fi
    python3 instrument.py "$arm"
    (cd "$arm" && CARGO_TARGET_DIR="$kit/build-$arm" cargo test --locked \
        --target x86_64-pc-windows-gnu -p larp-gpu --lib --no-run --message-format=json) > "$arm.jsonl"
    jq -er 'select(.reason == "compiler-artifact" and .target.name == "larp_gpu" and .profile.test) | .executable' \
        "$arm.jsonl" > "$arm.path"
done
python3 -B replay.py "$(cat original.path)" "$(cat fixed.path)" "$DXIL_DIR" --wine "$WINE" > actual.tsv
diff -u cache-results.tsv actual.tsv
```

For Linux, use an initialized dedicated Wine prefix with an appropriate D3D12 driver and a private display. The harness expects the usual Z: mapping to the host filesystem. On native Windows omit `--wine` and use test binaries built for that host. Each child initializes a device before setting the synthetic profile. [The verifier](replay.py) runs an isolated sequence per directory. It requires the expected failed assertions on the original executable and successful checks on the patched one. The recorded run used an additional independent 24-process replay of this script. Raw logs stay local.

## Build and test coverage

Rust 1.100.1, MinGW-w64, GE-Proton11-16, VKD3D-Proton, AMD `1002:13c0` RADV 26.2.4 and NVIDIA RTX 5060 Laptop 620.73.04 under private Xvfb displays. With the clean production candidate, the diagnostics application check passed with warnings. The shader source tests passed 3/3. The selected GPU manifest and shader-cache tests returned 14 passed, 0 failed and 2 ignored on each device. Native Windows and any title workload remain untested. This kit contains source and numerical measurements only. AI-assisted.
