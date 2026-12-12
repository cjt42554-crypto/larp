# Reproduce the study

## Offline data audit

Run these commands in the directory containing this file. The Python audit and negative checks use only Python 3.11 or later and its standard library. The optional solver check uses the system Z3 library. The recorded version was 4.13.3.0.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B kit/verify.py
python3 -B kit/negative.py
python3 -B kit/laws.py
```

The verifier reconstructs the expected words and wrong outputs, checks the reach table against container identities, compares test results by name, replays the CPU reductions, and checks reference digests, sample pairing and GPU time summaries. It does not execute a shader. The negative checks work on disposable copies and must reject a changed dword, a wrong lane, a false pass, a wrong size, a missing translation, a changed test result and a dropped timing pair. The optional solver run checks arithmetic laws and the slot model. With a command-line Z3, the SMT part can also be run as `python3 -B kit/laws.py --smt | z3 -in`.

## Get the pinned source

Use a separate Linux scratch directory. Set `REPO` to a local clone containing the upstream revisions. The changes are tracked on the public fork. An optional fetch is shown for an existing clone. The export helper uses the object database and a temporary index only. It refuses an existing destination. Use a new `OUT` for each experiment.

```sh
set -euo pipefail
export REPO=/path/to/larp
export OUT="$(mktemp -d)"
git -C "$REPO" fetch --no-tags https://github.com/cjt42554-crypto/larp.git refs/heads/research/wave64-leader-exchange
mkdir "$OUT/src" "$OUT/bin" "$OUT/replay"
for arm in main kept parent withkept correct first fused updated integrated guard-fix combined
do
    python3 -B kit/checkout.py "$REPO" "$arm" "$OUT/src/$arm" --patches
done
```

Omit `--patches` to export the named commits directly. With the flag, the source can be reconstructed using only the two upstream base commits and this package. Python needs a tarfile implementation supporting the data extraction filter. Each reconstructed tree must match the Git tree ID in [commits.tsv](results/commits.tsv). Never stack two patches both based on `updated`. `combined.patch` is the cumulative patch on that base. The [file table](results/files.tsv) lists the deltas against each patch base.

On the original machine the release tree was independently re-exported from `updated` with `combined.patch`, rebuilt with the kit and used to reassemble all three sets. The container and binding digests from 1,696 ordinary translations, 160 dot cases and 42 specializations agreed with the measurement builds.

## Toolchain

The recorded toolchain was Rust and Cargo 1.98.1, the x86_64 Linux host target, the x86_64 MinGW GNU Windows target, the POSIX MinGW compiler/linker, Clang 21 with AMDGCN enabled, DXC and DXV, and the locked Cargo dependencies of the two base revisions. Use a populated dependency cache or populate it first with Cargo in the selected source directories. The kit's builds use locked offline Cargo. Set `CLANG` to the Clang executable if it is not `clang-21`.

```sh
export RUSTUP_TOOLCHAIN=1.98.1
export CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0 CARGO_PROFILE_RELEASE_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
export DXC=/path/to/dxc DXV=/path/to/dxv
unset LANE_CLOCK LANE_INPLACE LANE_OVERLAY LANE_GUARDED PROBE_EXCHANGE PROBE_SEED
unset LARP_HOST_MAX_WAVE LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_SHADER_OPT LARP_DEFER_DISCARDS
```

Run the ordinary Rust tests in the exported tree. `cargo test --release --lib` covers only the library. The debug run includes the cache-manifest checks. Keep each test result line and exit code. No test here depends on a title installation.

```sh
(
    cd "$OUT/src/combined"
    cargo test --offline --locked -p larp-shader -- --test-threads=1
    cargo test --offline --locked --release -p larp-shader --lib -- --test-threads=1
    cargo clippy --offline --locked -p larp-shader --lib --tests
)
```

## Assemble, translate and validate

```sh
python3 -B kit/corpus.py "$OUT/corpus"
for group in masked dots
do
    python3 -B kit/special.py "$group" "$OUT/$group"
    cmp "$OUT/$group/fixtures.tsv" "results/$group/fixtures.tsv"
done
cmp "$OUT/corpus/fixtures.tsv" results/full/fixtures.tsv
for arm in main kept parent withkept correct first fused updated integrated guard-fix combined
do
    python3 -B kit/build.py "$OUT/src/$arm" "$OUT/bin" "$arm-all" nativeopt
    bash kit/run.sh "$OUT/bin/$arm-all-nativeopt" "$OUT/corpus" "$OUT/replay/all-$arm-host" host
done
python3 -B kit/capture.py "$OUT/corpus" "$OUT/replay/all-combined-host" host "$OUT/combined-host.tsv"
python3 -B kit/dxil.py "$OUT/validated.tsv" "$OUT"/replay/all-*-host/dump
```

The test helper is appended to a temporary copy of the crate. It calls the actual decoder, control-flow analysis, resource tracker and emitter. The runner verifies the exact case count beyond test completion. A few upstream inputs can refuse a constant or opaque lane mask. Those records have a zero length and an explicit reason. A different refusal stops the run. Use `--allow-baseline-errors` only when inspecting the known negative controls. DXV and DXC are external tools. The published [container table](results/containers.tsv) includes the two special studies as well.

## Physical replay

The shell runner expects an isolated, prepared Wine prefix with native D3D12, D3D12Core and DXGI, an explicit Vulkan ICD and `xvfb-run`. Set `WINE` to the Wine binary and `PROBE_PREFIX` to that prefix. Supply `NVIDIA_ICD` and `RADEON_ICD` as absolute paths. A physical measurement needs a real D3D12 adapter. The identity checks in [clock.rs](kit/clock.rs), [clock.sh](kit/clock.sh), [run.sh](kit/run.sh), [wine-library.sh](kit/wine-library.sh), [capture.py](kit/capture.py) and [pairs.py](kit/pairs.py) intentionally describe this machine. For a different adapter, update the expected IDs and marker text together and label the run separately. Do not bypass the adapter check. Keep launches sharing a prefix serial.

```sh
export WINE=/path/to/wine PROBE_PREFIX=/path/to/test-prefix
export NVIDIA_ICD=/path/to/nvidia_icd.json RADEON_ICD=/path/to/radeon_icd.json
for arm in updated combined
do
    python3 -B kit/build.py "$OUT/src/$arm" "$OUT/bin" "$arm-all" win
    for card in nvidia radeon
    do
        if [ "$card" = nvidia ]; then export PROBE_ICD="$NVIDIA_ICD"; else export PROBE_ICD="$RADEON_ICD"; fi
        for group in corpus dots
        do
            folder="$OUT/replay/$group-$arm-$card"
            bash kit/run.sh "$OUT/bin/$arm-all-win.exe" "$OUT/$group" "$folder" "$card"
            control=()
            if [ "$arm" = updated ]; then control=(--allow-baseline-errors); fi
            python3 -B kit/capture.py "$OUT/$group" "$folder" "$card" "$folder/check.tsv" "${control[@]}"
        done
    done
done
```

Repeat the full-set loop with an earlier arm to reproduce its row. The earlier base lacks the dot-product lowering. The guarded path has a separate runner so the public emitter's default selection cannot accidentally mask the case.

```sh
for arm in updated guard-fix combined
do
    LANE_GUARDED=1 python3 -B kit/build.py "$OUT/src/$arm" "$OUT/bin" "$arm-guard" win
done
export PROBE_ICD="$NVIDIA_ICD"
for arm in updated guard-fix combined
do
    folder="$OUT/replay/masked-$arm-nvidia"
    bash kit/run.sh "$OUT/bin/$arm-guard-win.exe" "$OUT/masked" "$folder" nvidia
    control=()
    if [ "$arm" = updated ]; then control=(--allow-baseline-errors); fi
    python3 -B kit/capture.py "$OUT/masked" "$folder" nvidia "$folder/check.tsv" "${control[@]}"
done
PROBE_EXCHANGE=1 bash kit/run.sh "$OUT/bin/updated-guard-win.exe" "$OUT/masked" "$OUT/replay/plain-nvidia" nvidia
```

Use `radeon` and its ICD to repeat on Radeon. Leave `PROBE_SEED` unset. The recorded run needed no seeded branch. An early, rejected fixture without the independent lane read could not establish the natural widening precondition. The accepted fixture does. The test checks that widening actually occurred.

To run the uninstrumented library use `winsuite` as the build kind. `kit/wine-library.sh` takes the executable, a new output directory, card and optional test arguments. It records the real test status in `status.txt` and checks the process and test count. The known suite failures are retained. Its exact hardware-only mask check uses `--ignored --exact emit::partial_wave_tests::a_select_in_the_second_half_of_a_wave64_reads_the_high_mask_word`. The new floating test uses `--exact emit::widen_tests::guarded_float_sources_and_accumulators_keep_the_first_active_lane`. A reproduction of that test before the fix uses only the `emit/mod.rs` hunk of the guard patch on `updated`.

## Native cost controls

The executable and host receipt names in the first translation loop are the inputs for these commands. Pick a logical CPU allowed by the host. The published measurements used 6.

```sh
CPU=6
python3 -B kit/compile-series.py "$OUT/bin" "$OUT/corpus" "$OUT/cost" "$CPU"
python3 -B kit/modes.py build "$OUT/src/fused" "$OUT/modes"
python3 -B kit/modes.py run "$OUT/modes" "$OUT/corpus" "$OUT/replay" "$CPU"
python3 -B kit/interleave.py "$OUT/corpus" "$OUT/replay" "$OUT/bin" "$CPU" "$OUT/batches"
```

The three-mode build changes only a scratch export. The selector exists only in this test binary. `hashes.tsv` and the standalone host records must agree for all modes. Repeated timings depend on host load and are not golden tests. The measured nanosecond grids are under [results/cpu](results/cpu/order.tsv).

## Paired dispatches

Set the same adapter and prefix variables as for physical replay. `kit/clock.sh` has distinct `emit`, `verify`, `time` and `reverse` operations. The first produces containers without a live GPU and invokes the external validator. The timing executable receives both containers as data after checking their bindings. Stage them before comparing. The small verification run is separate from the timed run.

```sh
mkdir "$OUT/clock"
python3 -B kit/workloads.py "$OUT/clock/guest"
for arm in correct first fused combined
do
    LANE_CLOCK=1 python3 -B kit/build.py "$OUT/src/$arm" "$OUT/bin" "$arm-clock" winopt
    for card in nvidia radeon
    do
        bash kit/clock.sh "$OUT/clock" "$OUT/bin/$arm-clock-winopt.exe" emit "$card" "$arm"
    done
done
driver="$OUT/bin/correct-clock-winopt.exe"
for card in nvidia radeon
do
    if [ "$card" = nvidia ]; then export PROBE_ICD="$NVIDIA_ICD"; else export PROBE_ICD="$RADEON_ICD"; fi
    bash kit/clock.sh "$OUT/clock" "$driver" verify "$card" acceptance correct combined
    bash kit/clock.sh "$OUT/clock" "$driver" verify "$card" publication first combined
done
bash kit/series.sh "$OUT/clock" "$driver" final correct combined 12
bash kit/series.sh "$OUT/clock" "$driver" transfer first combined 8
python3 -B kit/batched.py "$OUT/clock/batched.rs"
LANE_CLOCK=1 LANE_INPLACE="$OUT/clock/batched.rs" python3 -B kit/build.py "$OUT/src/fused" "$OUT/bin" batch winopt
bash kit/series.sh "$OUT/clock" "$OUT/bin/batch-winopt.exe" batch correct combined 6
```

The series script writes each timestamp file and its summary directly into the grid directory. A complete run also leaves one folder per adapter and round. Neither timing nor correctness reuses a shader cache from an application.

## Short chains and the threshold

The test-only `relaxed` variant keeps the same correctness and ordering checks. It relaxes the cost decision for short dependent chains. Its 48 generated containers were checked byte-for-byte against the initial cost experiment. The final gated source is `selected`. The `reference` variant only has the first optimization. `source` is the fully corrected pre-optimization control.

```sh
python3 -B kit/sweep.py "$OUT/short"
python3 -B kit/threshold.py "$OUT/src/fused" "$OUT/threshold"
for tag in reference selected relaxed source
do
    unset LANE_OVERLAY
    case "$tag" in
        source) arm=correct ;;
        reference) arm=first ;;
        selected) arm=fused ;;
        relaxed) arm=fused; export LANE_OVERLAY="$OUT/threshold" ;;
    esac
    LANE_CLOCK=1 LANE_INPLACE="$OUT/short/sweep.rs" python3 -B kit/build.py "$OUT/src/$arm" "$OUT/bin" "$tag" winopt
    for card in nvidia radeon
    do
        bash kit/clock.sh "$OUT/short" "$OUT/bin/$tag-winopt.exe" emit "$card" "$tag"
    done
done
unset LANE_OVERLAY
driver="$OUT/bin/reference-winopt.exe"
for card in nvidia radeon
do
    if [ "$card" = nvidia ]; then export PROBE_ICD="$NVIDIA_ICD"; else export PROBE_ICD="$RADEON_ICD"; fi
    bash kit/clock.sh "$OUT/short" "$driver" verify "$card" policy reference selected
    bash kit/clock.sh "$OUT/short" "$OUT/bin/source-winopt.exe" verify "$card" direct source selected
done
bash kit/series.sh "$OUT/short" "$driver" relaxed reference relaxed 6
bash kit/series.sh "$OUT/short" "$driver" policy reference selected 6
bash kit/series.sh "$OUT/short" "$OUT/bin/source-winopt.exe" direct source selected 6
python3 -B kit/batched.py "$OUT/short/batched.rs" "$OUT/short/sweep.rs"
LANE_CLOCK=1 LANE_INPLACE="$OUT/short/batched.rs" python3 -B kit/build.py "$OUT/src/fused" "$OUT/bin" repeat winopt
bash kit/series.sh "$OUT/short" "$OUT/bin/repeat-winopt.exe" sustained reference selected 6
```

## In-place verification

The clock source is reused as a correctness-only driver. `inplace.py` restores the input at the output address before each replay. The test does not run the ordinary timing loop. Each dispatch uses 2,048 groups and is compared with the original input image. Both runs use the same candidate with independent resets.

```sh
python3 -B kit/inplace.py "$OUT/inplace"
LANE_CLOCK=1 LANE_INPLACE="$OUT/inplace/inplace.rs" python3 -B kit/build.py "$OUT/src/combined" "$OUT/bin" inplace win
for card in nvidia radeon
do
    if [ "$card" = nvidia ]; then export PROBE_ICD="$NVIDIA_ICD"; else export PROBE_ICD="$RADEON_ICD"; fi
    exe="$OUT/bin/inplace-win.exe"
    bash kit/clock.sh "$OUT/inplace" "$exe" emit "$card" combined
    for ll in "$OUT/inplace/container/combined/$card/"*.dxil.ll
    do
        test "$(grep -c 'call void @dx.op.barrier' "$ll")" = 1
        grep -q 'call void @dx.op.barrier(i32 80, i32 13)' "$ll"
    done
    bash kit/clock.sh "$OUT/inplace" "$exe" verify "$card" repeat combined combined
done
```
