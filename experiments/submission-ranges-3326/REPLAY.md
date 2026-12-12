# Running the submission preparation checks

Use a local Git clone with `6bf24d1fb2da9621ddd9af4710727e5f2d2781ae` and its history. The earlier pin `67b7e005e44c8b204a94263b6de42084613d6dc9` has identical host and planner source. Run from the extracted package outside any Git worktree, with fresh scratch directories. The original runs used Rust 1.100.1 on Linux, Python 3, Git, Bash, coreutils, GNU patch and binutils. The Windows GNU target additionally needs the project build dependencies, MinGW x64, jq, Xvfb and a private preconfigured Wine prefix.

## Verify the published tables without a new build

```bash
sha256sum --check --quiet SHA256SUMS
for mode in batch guard select direct; do
    for c in 11 29; do
        python3 -B "$mode/analyze.py" "$mode/cpu-$c/samples.tsv" "audit/$mode/$c"
        diff -ru "$mode/cpu-$c" "audit/$mode/$c"
    done
done
for profile in host release; do
    for c in 11 29; do
        python3 -B early/check-host.py "early/$profile-$c/samples.tsv" "audit/early/$profile-$c"
        diff -ru "early/$profile-$c" "audit/early/$profile-$c"
    done
done
```

The four-way experiments use all 24 permutations of four methods. The two-way final uses 24 alternating pairs. In each table, `reference_ns` and `candidate_ns` are independent medians over blocks. The percentage statistics use the paired change within each block. The order-specific columns partition those paired changes by which side ran first.

## Native boundary and table checks

```bash
export LARP_REPO=/path/to/larp
bash replay-native.sh "$LARP_REPO" native
python3 -B identity/verify-layout.py "$LARP_REPO" queue-layout
diff -u identity/layout.tsv queue-layout/layout.tsv
diff -u identity/mutations.tsv queue-layout/mutations.tsv
```

The native script checks the one-piece, two-commit and staged patches produce identical files. It runs the native boundary probes and mutation controls, then compares deterministic tables. Compiler changes can affect sort comparison counts and allocation growth. The native scripts use `PLANNER_CPU` if supplied. The identity script needs the x86-64 Linux and Windows GNU standard libraries. Its standalone tests use placeholder function bodies and the extracted production declarations and table placement. The two full crate tests cover actual methods. No address-erased function is called by the standalone tests.

## Windows GNU builds

```bash
export PLANNER_WINE=/path/to/wine
export PLANNER_WINEPREFIX=/path/to/disposable-prefix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
export PLANNER_CPU=11
bash replay-target.sh "$LARP_REPO" bench-direct direct
bash replay-target.sh "$LARP_REPO" check-both both
```

Each invocation creates a separate source tree and target directory. Choose an available logical CPU or omit the affinity setting. Use role `planner` to test only the production optimization, `identity` for the layout test fix, and `baseline` for the pristine reference. On the original GNU release build, `baseline` and `planner` exit 101 at the address assertion described in [the report](README.md). Its reproduction is compiler-dependent. No benchmark timing success is inferred from a failed standard test run.

For the intermediate comparisons, use roles `batch`, `guard` and `select` in new output directories. To rerun the two earlier profiles that compare the small early-exit patch alone, use the separate commands below.

```bash
bash early/replay-host.sh "$LARP_REPO" early-test
PLANNER_PROFILE=release bash early/replay-host.sh "$LARP_REPO" early-release
```

## Optional device fixture

Run the generated binary in a D3D12-capable environment using a separate process with `LARP_GPU_TIMING` unset. Under Wine, configure VKD3D-Proton for the intended adapter and check the reported device identity. The default script intentionally uses no device.

```bash
exe="$(cat check-both/test-binary)"
env -u LARP_GPU_TIMING WINEPREFIX="$PLANNER_WINEPREFIX" "$PLANNER_WINE" "$exe" --ignored --test-threads=1 --nocapture --exact \
    queue::tests::suspend_returns_once_the_flights_in_the_air_have_landed
```

Check for a completed libtest line with one pass and no skips. The reference machine selected one hardware ICD at a time in an isolated display and prefix. Never use that result as a proxy for end-to-end submission latency.
