# Replaying the worker tests

## Check the included tables without building anything

From the experiment root, run these two commands. The Python checker requires Python 3.12+ with assertions enabled. It uses only standard-library modules.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
```

The verifier checks source and build digests, smoke controls and functional receipts, then reconstructs the paired tables in a temporary directory. The 12 pacing build receipts include the source fingerprints of the generated refill driver. The original binaries and multi-million-row event streams are outside this bundle. The aggregate evidence, raw-run checks and rerunnable inputs have different scopes.

## Rebuild and collect fresh data

Use a clone containing the common base and PR head, Bash, Python 3.12+, Git, Rust 1.100.1, the Linux target and the Windows GNU target. The builders export only the audio harness and required modules. The dependency cache must be populated for offline builds. The per-probe guides show how to build with network-enabled Cargo where required. For Windows GNU cross builds on Linux use a MinGW linker on `PATH` and set target-specific Cargo environment variables as appropriate. No installed game, audio device or GPU is required.

The runner accepts a fresh external output directory. Use the same directory for both runtimes. Choose cores that exist on the test host and keep the settings equal across the matched arms. Running these matrices takes tens of minutes and produces several hundred MiB of local logs. A rerun with a new host or runtime will produce different times.

```sh
repo=/path/to/larp
out=$(mktemp -d)
export RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}"
export BUILD_CPUS=16-19 PROBE_CPUS=4-7 IDLE_CPUS=8-11
bash run-probes.sh "$repo" "$out" linux

export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
export WINE=/path/to/wine
export WINEPREFIX=/path/to/initialized-disposable-prefix
bash run-probes.sh "$repo" "$out" wine
```

The two invocations use Linux as the build host. The runner checks for the pinned x86-64 Rust toolchain and calls the Windows binaries through Wine and `xvfb-run`. Use the [standalone instructions](kit/README.md) to adapt individual workloads to native Windows. A given platform is collected once per output directory. For another run start with a new directory.

The source and settings reproduce each recorded configuration. The combined script groups by runtime. The initial series grouped both platforms' main probes before the separate refill, idle and reactivation series. Each scenario alternates arm order. The scheduling of jobs outside a tested process is uncontrolled.

## Audit a fresh run

After both runtime passes, point the independent checkers at the output. Some checkers assume precisely the dimensions and counts in the runner. For custom cases the individual matrix programs still validate the observations.

```sh
python3 -B audit/audit.py raw "$out" --out "$out/check-basic"
python3 -B refill-audit/audit.py "$out" --out "$out/check-refill"
python3 -B refill-audit/raw_audit.py "$out" "$out/check-raw.tsv"
python3 -B single/check.py "$out" "$out/check-single" --raw
python3 -B idle/summarize.py --home "$out/policy" --receipts "$out/policy/receipts" --raw > "$out/check-idle.tsv"
python3 -B resume/compare.py "$out" "$out/check-resume" --raw
```

The active 3/4 smoke always has less ring capacity than requested. The intentionally starved smoke deactivates the producers before draining a prefilled ring. Treat these as positive shortage controls. Active workloads use the normal absolute tick schedule. A trial with missed demand can still yield a valid read-to-refill latency for the commands that were accepted.

## Other checks

- [The isolated native tests and three mutations](idle/README.md) probe lifecycle and notification behavior.
- [The pacing analysis](audit/README.md) covers actual worker ownership, CPU, resident memory and per-frame decode timing.
- [The command-to-publication audit](refill-audit/README.md) covers slot ordinals and tail completion.
- [The activation probe](resume/README.md) checks first PCM on enable, after reallocation of a voice and after idle intervals.

## Two series and one focused confirmation

The same probe suite was built from scratch a second time. The repeat summaries and source receipts live in [replication](replication/). The [independent comparison](review/compare.py) pairs the 764 pacing and smoke records per series and compares the 24 build receipts. The fixtures, source and probe fingerprints match. The binary hashes changed and the resume build affinity differed. The main verifier now checks both series, recreates the paired tables and cross-checks the [specific shortfall](episode/README.md).

The extra [Wine confirmation](repeat-even.sh) uses only the even 96-voice case, 300 ticks, four blocks per read. With the same Wine environment as above and a completed Windows GNU build in `$out`, run `bash repeat-even.sh "$out" "$out/confirm"`. The command leaves the main summaries untouched. The 64 confirmation processes are separate from the two series. The original raw logs and executables remain outside the bundle.
