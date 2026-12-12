# Reproduction

## Offline checks

Verify from the experiment directory with Python 3.11 or newer. The script recomputes the low ballot from the selected thread, enumerates bits below each lane, and checks every ordinary and shifted readback. It also checks host counts, lane-index coverage and stable code identities across input changes.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B check.py
```

## Hardware test

Use a local clone with both commits and a D3D12 adapter with Shader Model 6.6 and wave operations. Use fresh disposable exports. The following Bash example prepares the opt-in test without modifying the clone. Save the absolute bundle path first.

```sh
bundle="$PWD"
repo=/path/to/larp
a=6bf24d1fb2da9621ddd9af4710727e5f2d2781ae
b=8136ef6b1adf23cf537dabd5a98597bd9e67b89a
tree=$(git -C "$repo" merge-tree --write-tree --name-only "$a" "$b")
test "$tree" = d57c76ce6e08fbc3d64d3d7b77612bb662e0c0d0
out=$(mktemp -d)
git -C "$repo" archive "$tree" | tar -xf - -C "$out"
git -C "$out" apply --whitespace=error-all "$bundle/mbcnt-width-readback.patch"
```

On a native Windows test host in the export, run the following command. A skipped hardware check yields no width evidence. Require both the per-width success messages and a passed test.

```text
cargo test --locked -p larp-shader --lib -- emit::buffer_tests::gpu::mbcnt_readback_distinguishes_host_and_guest_wave_widths --ignored --exact --nocapture --test-threads=1
```

For a Windows GNU cross-build, set the MinGW linker, then use the test executable reported by Cargo with the same arguments after the separator. The measured builds used Rust 1.100.1 with test debug symbols and incremental compilation disabled.

```sh
cd "$out"
export CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
cargo +1.100.1 test --locked -p larp-shader --lib --no-run --target x86_64-pc-windows-gnu
```

The two adapters used their own Vulkan ICD selections in an initialized GE-Proton11-16 Wine prefix. VKD3D-Proton used D3D12, D3D12Core and DXGI. Each process was started in Xvfb with Vulkan and driver disk caches disabled. Retain the `Found device:` lines in local logs to identify the active adapter.

## Detailed readbacks and controls

1. Apply [the logging patch](readback-traces.patch) on top of [the test](mbcnt-width-readback.patch). Rebuild in an independent target directory. Run the exact ignored test in three new processes per adapter. Save combined stdout and stderr as `radeon-extra-width-rows.log`, `radeon-extra-width-rows-2.log`, `radeon-extra-width-rows-3.log`, and the analogous `nvidia-...` files.
2. Apply [the shifted-input patch](negative-input.patch) on top of the logging build. Rebuild and collect `moved` in place of `rows` in those six filenames. These six tests should fail at the final mismatch assertion. A missing adapter or unrelated failure does not count.
3. Point `collect.py` to the local log directory and a fresh output folder. It checks per-run status and calls standalone Microsoft DXV once per distinct container digest. The adapter checks in this collector target the RADV and RTX 5060 measurements in this bundle. Other machines may need their adapter labels and width sets adjusted.

```sh
cd "$bundle"
python3 -B collect.py /path/to/local-logs /path/to/new-tables --dxv /path/to/dxv
python3 -B check.py /path/to/new-tables
```

The stock comparison uses `emit::buffer_tests::gpu::a7_mbcnt_all_ones_fast_path_eliminates_countbits` without `--ignored`. Run it on unmodified main and on the trial merge before adding any of the above files. Run the same binaries with no name filter for the full library counts. [The optional original assertion markers](trace-confirmation.patch) apply to a separate trial-merge export. Raw machine logs and executables remain local.
