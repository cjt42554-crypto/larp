# Legacy multiply port and cache readback

The conservative port returned the required positive zero in all 47 strict cases on the physical Radeon with its measured host profile. At the same pin the unchanged lowering had three signed-zero failures, and the direct operand-select control had five. The host-identity replay also distinguished unknown-width and 64-lane translations after the identity update. [Strict results](results/strict.tsv) · [Cache results](results/cache.tsv)

This bundle uses the exact `b4d39f087516261f6912bd97a95ee8a68194033b` source. The operand-select form targets the fmulz pattern recognized by Mesa. The form and its AMD Wine gate come from the two #5565 commits. The current [conservative patch](guarded.patch) keeps main's early zero handling and final positive-zero select. It chooses the alternative form for a confirmed AMD host under Wine with a resolved maximum wave width of 64 and retains the existing lowering in forced-32 and lane-pair retries. The same startup device policy enters the shader cache identity and the warm manifest's translation settings. The [direct control](direct-control.patch) bypasses the final select in the alternative form. The [integer guard](legacy-zero-int32-guards.patch) compares the original integer values when both operands come from direct 32-bit integer conversions. [Pinned source](https://github.com/larpcity/larp/tree/b4d39f087516261f6912bd97a95ee8a68194033b)

## Recorded results

Each row below gives failures per replicate. The same counts were recorded three times. The integer-pair fixture reads 9,408 results per arm and physical adapter per replicate.

| Arm | Radeon actual, out of 47 | Radeon form forced off, out of 47 | Radeon lowering forced to 32 lanes, out of 47 | Radeon integer pairs, out of 9,408 |
| --- | ---: | ---: | ---: | ---: |
| `base` | 3 | 3 | 3 | 132 |
| `guarded` | 0 | 3 | 3 | 0 |
| `direct` | 5 | 3 | 3 | 132 |
| `integer` | 0 | 0 | 0 | 0 |
| `cross` | 0 | 0 | 0 | 0 |

The actual profile comes from the physical adapter's DXGI identity and reported wave capabilities. Recorded Radeon `1002:13c0` reported a maximum wave width of 64 and NVIDIA `10de:2d59` reported 32. Both ran under Wine. Each forced Radeon profile still executed on that Radeon and changed only the translation configuration. NVIDIA's actual profile returned zero mismatches across all arms in both fixtures. The guarded Radeon strict process still reported an assertion failure because its two forced profiles each found three mismatches. [Profiles](results/profiles.tsv) · [Integer pairs](results/integer.tsv)

The baseline failures involve signed or mixed signed/unsigned conversions. The direct control adds the inline `-2 × +0` and `-0 ×` right-hand inline `+2` cases. Each recorded mismatch is `0x80000000` where the fixture requires `0x00000000`. The fixtures use authored shader instructions and raw integer readback. The results cover synthetic shaders under Wine. Native Windows execution and title behavior remain untested. [Paired GPU timings](../timing/README.md) cover the synthetic chains in the sibling study. [Mismatches](results/mismatches.tsv) · [Strict fixture](strict.rs) · [Integer fixture](compare.rs)

The translation-only run produced 192 validated DXIL receipts. Its AMD form-off and forced-width profiles are modelled settings in Wine, with device creation disabled. The cache replay feeds two authored DXIL payloads to the real disk cache under a fixed synthetic shader key. Separate Wine processes set the translator's maximum width to 0, 32 or 64. Zero models an unknown maximum. With the host-policy additions omitted, the unknown and 64-lane profiles share both digests and produce eight wrong-payload hits across 28 accesses. With the additions, all 28 accesses are correct. The 32-lane profile is a control for the existing wave-width identity. The warm-manifest probe checks its translation digest. Manifest file loading, pipeline skips, and driver PSO creation remain outside that probe. [DXIL receipts](results/dxil.tsv) · [Cache sequences](results/cache.tsv) · [Cache probe](cache-probe.rs) · [Manifest probe](manifest-probe.rs)

## Verify the saved tables offline

Run the wrapper from this directory. It also works when called by a relative path from another directory.

```bash
bash reproduce.sh verify
```

The verifier checks coverage, expected mismatch bits, profiles, DXIL comparisons and every saved cache transition. It consumes the bundled TSV files and requires only Bash and Python 3. [Verifier](verify.py)

## Reproduce from the pinned checkout

Use a local Git clone that already contains the pin. Prepare Bash, Git, tar, Python 3 and jq, plus Rust 1.98.1 with the `x86_64-pc-windows-gnu` target, a MinGW-w64 C/C++ toolchain and a populated Cargo dependency cache. The build uses Cargo's offline mode. Keep the source export, build outputs and logs in a fresh working directory.

```bash
REPO=larp
OUT=port-replay
export RUSTUP_TOOLCHAIN=1.98.1
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
bash reproduce.sh stage "$REPO" "$OUT"
bash reproduce.sh build "$OUT"
```

Staging uses the existing probe installer and puts the five instrumented arms under `probe-*`. It also creates the guarded source reference and the `keyed` and `unkeyed` exports. Both cache arms use identical emitter code. Their source difference is the pair of identity additions and the fixture's revision label. The build phase creates Windows GNU `larp-shader` test images for all five probe arms and `keyed`, plus `larp-gpu` test images for both cache arms. [Probe installer](probes.py) · [Cache-arm installer](key-setup.py) · [Build command](build.sh)

Provide a Wine or Proton Wine executable, `xvfb-run` and dedicated prefixes with the usual `Z:` drive mapping. Use a physical readback prefix with working vkd3d-proton and separate ICD JSON files for the two adapters. The receipt checker expects the recorded PCI IDs and wave capabilities. Provide a separate Wine prefix for the no-device commands and a host DXIL validator executable that reports `Validation succeeded.`. Set these paths for your own setup. Relative paths are resolved in the caller's directory.

```bash
export LEGACY_WINE=tools/wine
export LEGACY_PREFIX=prefix-physical
export CHECK_PREFIX=prefix-no-device
export RADEON_DRIVER=drivers/radeon.json
export NVIDIA_DRIVER=drivers/nvidia.json
export CHECK_DXV=tools/dxv
bash reproduce.sh readback "$OUT"
bash reproduce.sh translate "$OUT"
bash reproduce.sh cache "$OUT"
bash reproduce.sh collect "$OUT"
```

- **Readback** runs the physical and converted-integer fixtures in separate processes and repeats them in `readback`, `readback2` and `readback3`. The collected records require complete output and the expected libtest status, including the numerical negative controls. [Readback runner](readback.sh) · [Receipt collector](collect.py)
- **Translation** emits and validates the five sets under `dumps` and the keyed profile payloads under `profile-export`. It uses the synthetic no-device Vulkan setup. [Translation runner](translate.sh)
- **Cache** uses the keyed profile payloads from the translation phase. It exercises both host-identity tests in each new process and writes the checked sequences under `key-replay`. [Cache runner](cache-check.py)
- **Collect** reconstructs and verifies the six TSV files under `replayed-results`. The stored tables remain available through the `verify` phase. [Phase wrapper](reproduce.sh)
