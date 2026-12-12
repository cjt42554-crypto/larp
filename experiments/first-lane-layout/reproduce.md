# Reproducing the first-lane results

## Offline verification

The distribution contains source, assembly words, measurements and digests. Run these checks from the package directory with Python 3.12+ and GNU coreutils. The saved-results checkers enforce the recorded observations, including baseline failures specific to these adapters.

```bash
set -euo pipefail
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
```

With a local Git repository containing the four objects below, plus GNU tar and clang 21, also run `python3 -B verify.py "$repo"`. That command reconstructs 13 source overlays in temporary exports, checks the original control and candidate files and applies the implementation on its own. `python3 -B dimension.py` reassembles the six GFX1036 bodies for both wave targets and checks 2,560 model words.

| Object | Use |
| --- | --- |
| [83dd1af6](https://github.com/larpcity/larp/commit/83dd1af615c19d35ec785069f89cf1d80f44560e) | Upstream base of the numeric correction |
| [06e8798f](https://github.com/cjt42554-crypto/larp/commit/06e8798f3e9c76b8ba8e75fde53cc263900c2fde) | Numeric parent and baseline for [tests only](new-tests.patch), [implementation only](standalone.patch) or [both](fix.patch) |
| [56dedf04](https://github.com/cjt42554-crypto/larp/commit/56dedf046d5372bb1911cf4eef22abb354254fd0) | Parent with the full patch, including its library tests |
| [aad14254](https://github.com/larpcity/larp/commit/aad142541251e01b348beb1e5ea20ed6cae6f83e) | Separate base for [numeric](aware.patch), [prototype](experiment.patch) or [bounded](bounded.patch) lowering |

Each patch in the last row is a complete alternative against that row's base. The [overlay builder](stage.py) inserts the multidimensional probe only in those experiments. A source checkout of the delivered child is sufficient for the small regression.

```bash
cargo test --locked --offline -p larp-shader --lib -- first_lane_reads_need_a_layout_only_for_varying_values
cargo test --locked --offline -p larp-shader --tests
```

Use a clean device environment. The opt-in library test is `emit::partial_wave_tests::a_select_in_the_second_half_of_a_wave64_reads_the_high_mask_word`. Its required wave32 capability and D3D12 support are checked on the test device. Check for explicit confirmation in the log, since an unsupported device can skip execution. [library.sh](library.sh) checks for that confirmation on a successful run.

## Recapture the physical matrix

Use absolute paths for `repo` and a fresh `out`. Provide an offline Cargo cache, the Rust 1.98.1 Windows GNU target, POSIX MinGW, Xvfb, an executable `SELECT_WINE`, an initialized disposable `SELECT_PREFIX` with native D3D12 and DXGI and the host root mapped to drive Z, ICD paths `RADEON_DRIVER` and `NVIDIA_DRIVER`, and paths `DXC` and `DXV`. Export all six device and tool variables. The recorded DXC reported `1.10.2611.19`. The explicit adapter log checks expect NVIDIA 5060 and AMD RADV. The test harness requires both devices for this exact schedule.

```bash
set -euo pipefail
mkdir "$out"
export RUSTUP_TOOLCHAIN=1.98.1
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
arms=(upstream-opt numeric-opt prototype-debug prototype-opt bounded-debug bounded-opt)
python3 -B build.py "$repo" "$out" "${arms[@]}" >"$out/builds.raw"
for arm in "${arms[@]}"
do
    for repeat in 1 2 3
    do
        for card in nvidia radeon
        do
            widths=3232,6432
            if [[ $card == radeon ]]; then widths=3232,3264,6432,6464; fi
            bash run.sh "$out/$arm-larp-shader.exe" "$out/geo-$card-$arm-$repeat" "$card" all "$widths" 64
        done
    done
done
python3 -B capture.py "$out" "$out/observed" "$DXV" "$out/builds.raw"
```

The group sizes and source types are fixed in [probe.rs](probe.rs). `SELECT_WIDTHS` selects the width pairs. The legacy wrapper's `all` and `64` arguments do not limit the workgroup shapes. Inspect the newly collected `programs.tsv` and `reads.tsv` directly when using a different platform. Validation and dump output live next to each fresh DXIL file. Baseline assertion failures are retained when they include structured readback output.

For the four small regression runners and both full library builds use the same environment. The saved full-suite baseline is the previous clean debug build of the parent, whose exact input hashes are checked by `verify.py`. The `wave-parent-debug` target below lets a new run build that baseline directly.

```bash
python3 -B build.py "$repo" "$out" wave-parent-debug wave-red-debug wave-green-debug wave-red-opt wave-green-opt >"$out/library.raw"
for card in nvidia radeon
do
    if [[ $card == nvidia ]]
    then
        export SELECT_ICD="$NVIDIA_DRIVER" SELECT_DEVICE='Found device: NVIDIA .*5060'
    else
        export SELECT_ICD="$RADEON_DRIVER" SELECT_DEVICE='Found device: AMD .*RADV'
    fi
    for mode in debug opt
    do
        bash library.sh "$out" "waves-$card-$mode-read" "wave-red-$mode" "wave-green-$mode"
    done
    bash library.sh "$out" "waves-$card-full" wave-parent-debug wave-green-debug
done
```

## Recapture translation costs

Use Rust 1.100.1 for the native release benchmark, the same local repository, and absolute tool paths. `cpu` selects an available logical CPU for the entire series. A fresh directory keeps the exported containers and the timing rows separate from the frozen results. `cost_check.py` expects the same static call counts and layout as this compiler snapshot. It imposes no thresholds on the measured durations.

```bash
set -euo pipefail
export RUSTUP_TOOLCHAIN=1.100.1
cpu=9
mkdir "$out/cost"
python3 -B cost_build.py "$repo" "$out/cost" >"$out/cost/builds.raw"
python3 -B cost_run.py "$out/cost" "$cpu" "$DXC" "$DXV" "$out/cost/series"
python3 -B cost_check.py "$out/cost/series"
```

The package excludes compiled executables, DXIL and driver files. Verifying saved metadata does not re-run DXV or the devices. The fresh-capture steps perform those operations.
