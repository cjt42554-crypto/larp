# Selected compute-zone reports for #4184

Apply [the display patch](cardzones-display.patch) to `d5d83e63a85c62970a0ddea78c22e15b499e9d16` on both sides of a local A/B. The patch uses zero-context hunks against this exact revision. It adds one structured line to the ordinary `cardzones::report()` when `LARP_CARD_TIMES` already reports. It reads `SUMS` after the existing queue-local snapshot and before the top-forty display. The existing timestamp capture, queue-clock lookup, list limits and report cadence remain in use. The patch adds CPU formatting and an INFO log line. [Four public program identifiers](https://github.com/larpcity/larp/issues/3299) · [Numerical discussion](https://github.com/larpcity/larp/issues/4184)

Each line includes the frame count since the previous report, the original count of marks that full lists could not take, and separate graphics and compute queue records. Every selected program has an observed stretch count, sum of duration ticks and longest stretch in ticks, or `null` when the queue's sums contain no matching mark. The queue clock is the existing frequency, or `null` when unavailable. A recorded zero tick count stays zero. The full-list count applies across queues and has no program identity. It flags incomplete capture even when a program has observed stretches. The four names work with both bare `compute <hash>` labels and `LARP_SHADER_NAMES` display labels ending in `[compute <hash>]`.

A stretch is the interval between two existing GPU timestamps. Consecutive work may share a mark. Dispatch calls require a separate counter. The metrics describe instrumented GPU zones, which can overlap across queues. Frame-normalized zone time uses the number of presented frames as its denominator. Measuring frame intervals requires a separate capture. The patch is independent of the shader wave-counter experiment.

## Analyze

Copy `tools/queue-report/` from this bundle over the pinned checkout's existing directory. The analyzer reuses its UTC, text-encoding and wrapped-log readers. Python 3.9 or later is sufficient.

```sh
git apply --unidiff-zero --whitespace=error-all /path/to/cardzones-display.patch
cd tools/queue-report
python3 cardzones_ab.py windows fixtures/cardzones/baseline.log
python3 cardzones_ab.py compare fixtures/cardzones/baseline.log \
  fixtures/cardzones/candidate.log fixtures/cardzones/pairs.tsv
python3 -m unittest
```

The paired manifest always gives a unique pair label and the exact two report timestamps. Match corresponding windows with the same capture protocol. The captures can have different timestamps and different presentation counts. Absent or reused report timestamps are rejected. Whole captures and the pairing subset are both recorded in the JSON, along with the raw ticks, clock, maximum observed stretch and missed-mark coverage for each window.

The reported average per frame divides the sum of clock-converted durations by the frame counts in usable windows. The per-stretch average divides the same kind of durations by the observed stretch counts in usable windows. The paired aggregates use only pairs with both sides usable for the specified metric, and keep the respective frame or stretch weights for each side. A zero-frame window can still contribute stretches. Missing marks or clock values do not contribute time, and coverage reports the window and frame counts alongside the results. A relative delta is null when its baseline is zero. A full-list flag remains visible with the affected pair, even when its observed data can be averaged.

The authored sample covers both queues, unequal frame and stretch denominators, a measured zero, a zero-frame window, missing zones, missing clocks and lost marks. For `f8425d3c03df62a0` on graphics it yields two of four clocked frame pairs with a weighted change of +25.00%, and three of four clocked stretch pairs with +71.43%. The inputs are synthetic.

## Verify

Run `bash verify.sh /path/to/larp` to check the package hashes, apply the patch to a temporary archive of the exact revision, verify the patched Rust file hashes, run the existing queue-report tests and eight new tests, and parse the synthetic log produced by the real report entry. The expected Rust hashes were recorded after applying the original contextual patch to the same revision. [Patched Rust hashes](evidence/applied-files.sha256)

The patched Windows GNU `larp-gpu` test executable passed two selector tests and the ignored `cardzones::report_smoke::the_normal_report_preserves_raw_zones_without_a_host_clock` test. The latter starts with `LARP_CARD_TIMES=1`, makes no host device, passes invented timestamps through the actual `sum` and `report` paths, and confirms the original and structured logs are both emitted. The second call verifies the window reset. The captured structured lines were then parsed by the Python tool. [Normal-entry CPU smoke](evidence/normal-report.log)

To repeat the Rust tests, build the patched `larp-gpu` library tests on Windows or with a Windows GNU cross toolchain. Run the selector tests with `cargo test -p larp-gpu --lib cardzones::selected::tests`. Run the smoke test in its own process with `LARP_CARD_TIMES=1` and pass `--ignored --exact cardzones::report_smoke::the_normal_report_preserves_raw_zones_without_a_host_clock` to the library test executable. These tests exercise the report without a GPU or title data.
