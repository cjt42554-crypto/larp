# Combined shader tests after the IR and shader-cache changes

The [tested integration commit](https://github.com/cjt42554-crypto/larp/commit/4dacbf7fa0b093cc291e0e4d0b92b4d2f94923da) passed all **290 default Windows GNU library tests** on each physical adapter under Wine. Seven additional tests were ignored per adapter. I ran the three non-benchmark checks separately with their prerequisites. All passed. Native Linux unit and integration tests also passed.

## Revisions

- `upstream` is [aad14254](https://github.com/larpcity/larp/commit/aad142541251e01b348beb1e5ea20ed6cae6f83e).
- `combined` is the [six-commit branch](results/tested-history.tsv). It retains both upstream and [PR #6012 at 264d72cf](https://github.com/larpcity/larp/commit/264d72cfed447d24831901996919443f19a37b58) as parents of the trial merge. Then it applies the independent quotient test reference, [legacy zero correction](sign.patch), [bounded point-sampling experiment](center.patch), [pixel target fixture correction](target-signature.patch) and [numeric mask correction](tested.patch). The tested files in the branch are identical to the Linux and Windows build inputs.
- `broadcast` adds [a separate first-lane trial](linear.patch) in temporary exports only. That change handles a narrower group of straight-line programs and needs separate cost and coverage work. It is excluded from the linked integration commit.

| Environment | Upstream pass / fail / ignore | Combined | Broadcast experiment |
| --- | ---: | ---: | ---: |
| Linux x86-64, Rust 1.100.1, unit and integration | 254 / 0 / 6 | 256 / 0 / 6 | 256 / 0 / 6 |
| Radeon `1002:13c0`, RADV 26.2.4 | 284 / 4 / 6 | 290 / 0 / 7 | 290 / 0 / 7 |
| RTX 5060 Laptop `10de:2d59`, 620.73.4 | 287 / 1 / 6 | 290 / 0 / 7 | 290 / 0 / 7 |

[Linux names](results/linux.tsv) · [Wine names](results/windows.tsv) · [Additional executions](results/opt-in.tsv). The two device rows used Rust 1.98.1 Windows GNU under GE-Proton11-16, VKD3D-Proton and Xvfb. Each process saw a single Vulkan ICD. No native Windows or game assets were involved. A green suite does not establish an in-game improvement.

## What changed

- The quotient test's CPU reference failed on both devices. The point boundary, legacy signed zero and deterministic lane-count tests also failed on Radeon. The three additional tests in `combined` and `broadcast` consist of two new default tests and an opt-in hardware test. No previous pass regressed. The test-only quotient reference, pixel signature and deterministic lane fixture address test behavior. The bounded point path, zero sign and numeric selector also affect generated code.
- The 13 explicit executions are three disassembly checks, six 6×6 group readbacks with 36 expected values and 28 untouched padding words, and four select tests checking the two halves of a wave and a first-lane broadcast. The compiler test needs the Windows DXC binaries. The select checks need SM 6.6 and wave32 hardware. The stored results require a confirmation from the actual test body.
- [The separate observer](writer.rs) applied two host profiles and generated 136 input keys per tree. All **408** containers passed DXV. [Lengths and digests](results/containers.tsv) show changes in exactly 30 listed, non-truncated point fixtures and the six signed or mixed products. Binding records agreed byte for byte. The separate broadcast trial produced no additional change on these 136 controls.
- [The lane-specific corpus](https://github.com/cjt42554-crypto/larp/tree/e2cad5254846d711432992c3775fcb0018c728c1/experiments/numeric-select-readback) distinguishes the first-lane trial from the published numeric fix. [Pixel parity](https://github.com/cjt42554-crypto/larp/tree/4f1e06d39add0b15df72135d51b389b637610581/experiments/pixel-lane-parity-6196) and [legacy product timing](https://github.com/cjt42554-crypto/larp/tree/632ab9351d0512df36a2eb1251df39d6112ea359/experiments/legacy-product-study-5565) document independent tradeoffs. The integration branch is an experiment, with no frame-time claim.

## Verify

The [Windows GNU build receipts](results/builds.tsv) and [instrumented builds](results/observers.tsv) use the field order in [stage.py](stage.py). Each row has a label, the source commit or merge tree before overlays, six ordered source SHA-256 digests and the binary SHA-256. The checker verifies the pinned history against the six tested files when given a local clone. It needs both parents and the fork branch available locally. No checkout is modified.

```bash
set -euo pipefail
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
python3 -B verify.py "$repo"
```

For a fresh run use Python 3.12+, GNU tar, Git, Xvfb, the named Rust targets and offline Cargo cache. Set an absolute fresh `out`, an absolute clone path `repo`, and export `LEGACY_WINE`, `LEGACY_PREFIX` with the native D3D12 libraries, `CHECK_PREFIX` for device-free work, `CHECK_DXV` and `WINDOWS_DXC` (directory containing `dxc.exe` and `dxil.dll`). Supply absolute `RADEON_DRIVER` and `NVIDIA_DRIVER` ICD paths. Wine Z maps to the host root. Commands assume POSIX MinGW tools on PATH.

```bash
set -euo pipefail
mkdir "$out" "$out/results" "$out/linux"
python3 -B stage.py "$repo" "$out/linux" upstream combined broadcast
for name in upstream combined broadcast
do
    (cd "$out/linux/$name" && RUSTUP_TOOLCHAIN=1.100.1 CARGO_TARGET_DIR="$out/target-$name" cargo test --offline --locked -p larp-shader --tests -- --test-threads=2) >"$out/$name-linux.log" 2>&1
done
export RUSTUP_TOOLCHAIN=1.98.1
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
python3 -B build.py "$repo" "$out" upstream combined broadcast >"$out/results/builds.tsv"
python3 -B build.py "$repo" "$out" write-upstream write-combined write-broadcast >"$out/results/observers.tsv"
export CHECK_WINE="$LEGACY_WINE"
bash serialize.sh "$out"
LEGACY_PREFIX="$CHECK_PREFIX" LEGACY_ICD="$out/absent.json" bash extra.sh "$out" tools
unset LEGACY_FILTER
for card in radeon nvidia
do
    if [[ $card == radeon ]]
    then
        export LEGACY_ICD="$RADEON_DRIVER" LEGACY_DEVICE='Found device: AMD .*RADV'
        arms=(upstream combined broadcast)
    else
        export LEGACY_ICD="$NVIDIA_DRIVER" LEGACY_DEVICE='Found device: NVIDIA .*5060'
        arms=(broadcast combined upstream)
    fi
    bash extra.sh "$out" "$card"
    bash suite.sh "$out" "integration-$card" "${arms[@]}"
    export SELECT_WINE="$LEGACY_WINE" SELECT_PREFIX="$LEGACY_PREFIX"
    export SELECT_ICD="$LEGACY_ICD" SELECT_DEVICE="$LEGACY_DEVICE"
    bash select-test.sh "$out" "integrated-$card-read" combined broadcast
done
python3 -B collect.py "$out" "$out" "$out/results"
for name in windows linux opt-in containers
do
    cmp "results/$name.tsv" "$out/results/$name.tsv"
done
```

Driver changes can affect the baseline failures. Review new captures independently if your setup differs. AI-assisted. Cache: FULL for the combined emitter changes.
