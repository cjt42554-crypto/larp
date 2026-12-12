# XMA worker timing at 5857cebf

Against `35746f06`, the [updated two-worker PR](https://github.com/larpcity/larp/pull/2458) lowered the P95 time to the last replacement block in **24 of 24 balanced, four-block pairs**. The plain build spent more process CPU time in each of the four groups. Both measurements use synthetic XMA. The [worker test and independent PCM check](https://github.com/cjt42554-crypto/larp/tree/f6e6d080eff0130eac42ae07ab12c9f3c0181a40/experiments/xma-pcm-progress-2458) are separate from these unmodified timing inputs.

| Runtime | Voices | Ring / read | Main P95 µs | Head P95 µs | Paired P95 change | Plain CPU change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Linux | 16 | 12 / 4 | 342.9 | 187.8 | −44.2% | +11.0% |
| Linux | 96 | 4 / 4 | 1381.2 | 943.6 | −31.5% | +33.2% |
| Wine | 16 | 12 / 4 | 384.3 | 204.7 | −46.3% | +25.4% |
| Wine | 96 | 4 / 4 | 1341.8 | 1056.2 | −21.2% | +25.0% |

Each row uses six alternating fresh-process pairs per measurement. The endpoints are medians of per-process P95s, and the percentages are medians of within-pair changes. Process CPU comes from separate plain runs. The observed Wine process CPU increments were multiples of 10 ms. These are CPU time costs for the harness. [Pair data](results/check-refill/matched_deltas.tsv) · [Refill summaries](results/check-refill/latency_by_scenario.tsv) · [CPU and RSS](results/check-basic/resources.tsv)

**Placement matters.** When all active contexts map to just one worker (all even or all odd slots), four-block paired P95 changes range from −2.9% to +0.9%. The balanced result does not establish a comparable gain for arbitrary voice placement.

## Delivery and 1-block events

- The [312 plain and decode-observer trials](results/check-basic/delivery.tsv) delivered 20,275,200 of 20,275,200 blocks at the 16- and 96-voice settings.
- The separate [four-block refill observer](results/check-refill/coverage.tsv) delivered all 10,137,600 requested blocks in the normal and busy matrices. Intentional starvation in the smoke controls is outside these totals.
- At 16 voices, one-block rings and one block per 2.667 ms tick, two events affected all 16 voices for one tick each. The [Linux observer](results/check-refill/timed_shortfalls.tsv) missed 16 of 460,800 blocks on the head with even slots, round 1. The [plain Wine matrix](results/check-single/delivery.tsv) missed 16 of 921,600 on the base with odd slots, round 7. Totals include both arms and both platforms within each matrix. The two events occurred in different observer and runtime combinations.

The [Linux timestamps](events/timeline.tsv) cover 6,384 accepted reads and their corresponding replacement publications. Tick 16 at 42,666,656 ns was the only missing tick. Replacements following tick 15 reached the rings at 43,036,244–43,039,791 ns. Their earliest arrival was 369,588 ns past target, exceeding the run's maximum dispatch lateness of 93,728 ns. One slot row per voice is retained for [both events](events/voice.tsv). The plain Wine build records no per-request timestamps. The data establish when the observed shortage occurred, without identifying a scheduling cause or audible effect.

## Scope

The base and head differ only in the audio module at these pins. The probe runs on an AMD Ryzen 9 9955HX, Linux and GE-Proton11-16 Wine, release Rust 1.100.1, affinity 4–7. The first arm has one software decoder worker and the second splits slots across two. The requested priority is 1. All results use a synthetic mono fixture, no title or audio device. Separate builds report plain process cost, frame decode-to-ring time and read-to-refill time. Observer latency starts at an accepted ring read. Each paired last-block value uses only requests with all requested publications observed. No game mixer or output device was measured. Other work ran on separate logical processors. The measurement cannot isolate shared power or frequency effects.

## Verification

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
python3 -B shortfalls.py
```

[The verifier](verify.py) checks the hashes of all 12 builds' source inputs, validates smoke cases and reconstructs the process-level summaries. [The event checker](shortfalls.py) validates every per-slot timestamp, read sequence, release-to-publication chain and the missed tick. Raw frame and refill streams are omitted from the bundle. The [raw audit summary](results/check-raw.tsv) records the independent pass over all 260 compressed refill logs at collection time.

To measure again, use an existing clone with both commits, Python 3.12+, a Rust 1.100.1 toolchain with the Windows GNU target, a configured MinGW linker with static linkage, cached dependencies, an initialized disposable Wine prefix, and taskset. Select available CPU numbers and use a fresh result directory. The collection commands below leave the user's checkout untouched. Timing and event counts are expected to vary.

```sh
repo=/path/to/larp
out=$(mktemp -d)
export WINE=/path/to/wine WINEPREFIX=/path/to/disposable-prefix
export BUILD_CPUS=16-19 PROBE_CPUS=4-7
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
bash run-probes.sh "$repo" "$out" linux
bash run-probes.sh "$repo" "$out" wine
python3 -B audit/audit.py raw "$out" --out "$out/check-basic"
python3 -B refill-audit/audit.py "$out" --out "$out/check-refill"
python3 -B refill-audit/raw_audit.py "$out" "$out/check-raw.tsv"
python3 -B single/check.py "$out" "$out/check-single" --raw
python3 -B capture.py "$out" "$out/collected"
python3 -B verify.py "$out/collected"
```

AI-assisted. Cache: NONE.
