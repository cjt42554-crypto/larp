# Physical shader suite on the Windows GNU integration branch

The [trial at e95db2be](https://github.com/cjt42554-crypto/larp/commit/e95db2be7a4fc1625292e397dd070d2e09117711) passed all 285 default shader library tests on each physical adapter under Wine. Each run included the same 291 test names with six opt-in cases. These are tests of a combined research branch. The two production changes increase instruction count, and the evidence makes no game timing or visual claim.

| Physical device through Wine | Main b6326a02 | Trial e95db2be |
| --- | --- | --- |
| RADV 26.2.4, 1002:13c0 | 281 passed, 4 failed | 285 passed |
| RTX 5060 Laptop, 10de:2d59, 620.73.4 | 284 passed, 1 failed | 285 passed |

[Per-test results](evidence/tests.tsv) · [Suite counts and executable hashes](evidence/suites.tsv) · [Input files](evidence/source.tsv)

## What changed

1. [PR 6012](https://github.com/larpcity/larp/pull/6012) at `8136ef6b` is a parent of the [trial merge](https://github.com/cjt42554-crypto/larp/commit/ec865b1d8b4f98bc27d8bee2e70d6dcf0e691c6d). Its deterministic lane-count check prevents multiple lanes from writing one result. The old test requested lane 0's 5 and read 36 on Radeon. See [the independent per-lane readback](https://github.com/larpcity/larp/pull/6012#issuecomment-7647989657).
2. [The CPU reference](quotient.patch) keeps the low product in binary32, then widens the high product and addition. For width 3 and input 3, both base runs had `0x3edb6db6` versus the expected `0x3edb6db7`. This is the Windows GNU reference calculation before GPU execution. The [integer oracle](https://github.com/cjt42554-crypto/larp/tree/4b13007cf8ae09baed499ff664acf1a92682fe9d/experiments/windows-gnu-tests) checks 131,054 codes.
3. [The zero-sign check](integer.patch) uses integer comparisons when both inputs are direct 32-bit integer conversions. Converting signed −3 and zero, then multiplying, had returned `0x80000000` for the Radeon hardware check. The required zero is positive. This guard has a measurable cost on chains of dependent conversions.
4. [The bounded point helper](center.patch) chooses the texel under a 1/256-texel rounding model and sends its center to the sampler. The main Radeon test read 1 where 0 was expected at `u=0.012473958`, mip 0. The helper applies to the existing listed immediate point samplers, finite coordinates of magnitude up to 10 and positive sizes up to 16,384. Outside that domain it uses the earlier offset. Addressing, level selection, offsets, linear filtering and the list of eligible programs are unchanged. The model describes the experiment. The original hardware's exact sampling grid remains unmeasured.

The [CPU derivation and check](math/README.md) cover fused and separately rounded arithmetic. Across 303,448 coordinate/size pairs, candidate values differed 83,990 times. Every final center matched the exact floor and signed-high model. The 15-bit negative control fails under both rounding models. A different multiply-add rounding rule, different sampler precision, or an out-of-range tap requires separate validation.

## Six additional tests

[Opt-in checks](evidence/extra.tsv) ran separately. The DXC disassembly test passed on main and the trial. Both physical devices on both builds returned the expected 36 values and left all 28 padding words zero for the partial wave. All four release benchmarks executed once per build. The seeded 50-module BLAKE3 digest matched. These short benchmark invocations check completion and digest equality. They cannot characterize a performance distribution. Software WARP was unavailable, so optional WARP paths in the normal tests were skipped. No application or game files are needed.

## Writer comparison

[Main changed its bitcode writer](https://github.com/larpcity/larp/pull/4316) during testing. The [synthetic corpus](writer.rs) includes both host profiles, five address modes, three offsets, two filter flags, two listing choices, four integer signedness pairs and four raw multiplication depths. Microsoft DXV accepted all 544 emitted containers. For each of the two code variants, the 136 containers and binding records were byte-identical across the `b4d39f08` and `b6326a02` writer revisions. The only change in the shader crate between those main snapshots is in the writer file.

[The comparison](evidence/serialization.tsv) stores one digest per identical pair. Within a writer, the integrated trial changed 30 eligible point cases and six integer conversion cases. The unsigned × unsigned fast path and every binding record stayed unchanged. The corpus exercises generated DXIL. Physical behavior is covered separately by the library tests.

## Reproduce

Requires Linux, a Git clone with [the source pins](stage.py), Python 3, jq, a Rust 1.98.1 Windows GNU cross-build with cached locked dependencies, Xvfb, GE-Proton11-16 or a compatible Wine runtime, working physical D3D12 support, a Windows DXC distribution and a Linux DXV executable. This run used the POSIX MinGW linker and static linkage with uuid. Use disposable Wine prefixes. The merge check may write unreferenced objects to the local Git object store and leaves references, the index and checkout intact.

The first two checks work directly on the included summaries. Both CPU models run on synthetic values. The signed-high comparison checks 783,966 indices and 1,703,976 center pairs.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
```

For the builds, run in this directory with `repo` pointing at the local clone. Select a new scratch directory with enough space for isolated source exports and both Cargo profiles.

```sh
export RUSTUP_TOOLCHAIN=1.98.1
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
repo=/path/to/larp
out=$(mktemp -d)
mkdir "$out/observed"
python3 -B stage.py "$repo" "$out" main trial emit-old-main emit-main emit-old-trial emit-trial
bash build.sh "$out" larp-shader main trial emit-old-main emit-main emit-old-trial emit-trial
export CHECK_WINE=/path/to/wine CHECK_PREFIX=/path/to/initialized-headless-prefix
export CHECK_DXV=/path/to/dxv WINDOWS_DXC=/path/to/windows-dxc-directory
bash serialize.sh "$out"
python3 -B compare.py "$out" "$out/observed/serialization.tsv"
cmp evidence/serialization.tsv "$out/observed/serialization.tsv"
bash release.sh "$out" build trial main
bash release.sh "$out" run main trial
export LEGACY_WINE="$CHECK_WINE" LEGACY_PREFIX="$CHECK_PREFIX" LEGACY_ICD="$out/no-device.json"
bash extra.sh "$out" tools
```

The physical filters below match the two recorded adapters and Linux driver files. Other hardware may produce different base failures. The checker intentionally reports such differences.

```sh
export LEGACY_PREFIX=/path/to/initialized-physical-prefix
unset LEGACY_FILTER
export LEGACY_ICD=/usr/share/vulkan/icd.d/radeon_icd.json LEGACY_DEVICE="Found device: AMD .*RADV"
bash suite.sh "$out" radeon main trial
bash extra.sh "$out" radeon
export LEGACY_ICD=/usr/share/vulkan/icd.d/nvidia_icd.json LEGACY_DEVICE="Found device: NVIDIA .*5060"
bash suite.sh "$out" nvidia trial main
bash extra.sh "$out" nvidia
python3 -B harvest.py "$out" "$out/observed"
python3 -B verify.py "$out/observed"
```

AI-assisted. Cache: FULL for the integration branch. The experiment package contains text, source and digests only.
