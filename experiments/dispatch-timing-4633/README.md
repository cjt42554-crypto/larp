# D3D12 timings for individual formula dispatches

Use one optional build of [#4633](https://github.com/larpcity/larp/pull/4633) at `7e1d96cdc2730726d36e0b8fe446b0eaceb92a73` to compare the original translation with the formula replacement. The [source commit](https://github.com/cjt42554-crypto/larp/commit/8f091d8d1d9494aab1c3dfe86f34b80d426ed25a) adds the Cargo feature `selected-dispatch-timing`. The [patch](selected-dispatch-timing.patch) produces the same Git tree. Default features, shader code and pipeline cache keys stay unchanged.

## What a row measures

The probe selects the original guest hash `0aa7934094794dbf` after binding and places two D3D12 timestamp queries around each actual direct host `Dispatch`. Split calls have independent pairs and the dimensions of each host call. Other programs and indirect execution are outside this probe.

The list owns storage for 128 complete pairs. Closing the list resolves the queries. The existing asynchronous completion fence determines when the mapped readback can be consumed. No new GPU wait is added to application submission. The queue's own timestamp frequency converts ticks to time. The clocks of different queues do not share a time origin. [D3D12 timing reference](https://learn.microsoft.com/en-us/windows/win32/direct3d12/timing)

A replayed list can overwrite its own timestamps. On the first callback, the probe counts later references to the same list in the flight. It discards ambiguous pairs and records the additional executions before exposing any rows from that recording. Later callbacks are idempotent. The normal path does not allocate a copy of the submission order.

Each `selected dispatch timing: v1` record is a report window with landed rows and cumulative counts. The counters cover lists that have reached close or discard. A list still being recorded remains private. `observed` counts selected calls once per recording. `pending` counts closed pairs awaiting retirement. `abandoned` covers unsubmitted or ambiguous pairs, and `repeats` counts the extra selected calls. Other loss fields track allocation, capacity, clock availability, invalid readings and overflow of the 16,384-row report buffer. The report cadence measures fence landing, so it does not identify exact display frames.

## Build and compare

Use Python 3.12+, Git, a Larp build environment and a clone containing the pinned head. The setup script uses a temporary index, exports a new directory and verifies the complete candidate tree ID. No existing checkout is edited.

```sh
git -C "$REPO" fetch --no-prune --no-tags origin refs/pull/4633/head
python3 prepare.py "$REPO" ./probe
(cd probe && cargo build --locked --release -p larp --features selected-dispatch-timing)
```

Keep `LARP_GPU_TIMING` unset. Its synchronous path has no asynchronous landing. Leave `LARP_CARD_TIMES` off and use `LARP_LOG=info`. Collect complete reports from the start of each process. Keep the same executable, graphics device, driver, route, camera, settings, cache preparation and input sequence in both arms. [The folder splitter](https://github.com/cjt42554-crypto/larp/blob/45913b4277f7b7685942fb0881ea206d99ae57c6/experiments/facial-4633-7e1d96dc/loader/split_replacements.py) changes only the formula replacement. Verify that the original translation runs in the off arm. The program identifier alone does not prove which implementation was active.

```sh
python3 -B dispatch_report.py a.txt b.txt --a-windows 4 12 --b-windows 5 13
```

The ranges are inclusive and illustrative. The reader checks window sequence and cumulative count conservation. It groups intervals by host queue and XYZ dimensions and reports p50 and p95 in microseconds using linear interpolation. It retains zero-duration intervals. If either arm has missing samples or pending pairs across a boundary, all deltas are withheld. An unmatched shape or a change of queue frequency between arms also suppresses the affected deltas. Check the sample counts and matched shapes before drawing conclusions. A clean report alone cannot prove route equivalence or detect a missing final report after a crash.

Queries can perturb timing. Contention with other workloads is part of elapsed GPU time. Measure actual frame intervals separately with the optional probe disabled. Do not derive frame p50/p95 by averaging report percentiles.

## Verification with authored inputs

The [hardware experiment](hardware/hardware_checks.rs) uses [a synthetic compute kernel](hardware/counter.hlsl). Both physical devices ran all four scenarios, with graphics and compute host queues, which both use DIRECT lists on this revision. Each recording also had one untimed control dispatch with an independent output word. Both cards produced the same coverage.

| Scenario | Recorded calls | Exported pairs | What the first callback exposed |
| --- | ---: | ---: | --- |
| Full and reuse | 266 | 266 | Every pair landed. The next recording reused its allocation. |
| Capacity | 272 | 266 | All writes completed. Six calls were explicitly untimed. |
| Missing allocation and clock | 22 | 0 | 12 calls had no allocation and 10 pairs had no supplied frequency. |
| Repeated recording | 24 | 10 | 14 pairs were discarded and 14 extra calls counted. The next two five-call recordings timed normally. |

The repeated case actually executes the same closed list twice, with a fence wait before resubmission. It verifies that the resolved tick changed and snapshots the report between the two callbacks. It supplies the known extra execution count to the landing hook. The test makes no claim about overlapping submissions of one list. [Execution requirements](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12commandqueue-executecommandlists)

The fixture supplies its own D3D12 device for the initial allocation and a queue clock after its test fence. It exercises the production recording path for subsequent calls, close, resolve, accounting, logging and parsing. It bypasses original program selection and full application flight management. It includes no game assets or title measurements. [Numeric hardware results](hardware/results.tsv) cover AMD `1002:13c0` (RADV 26.2.4, 100 MHz) and RTX 5060 Laptop `10de:2d59` (620.73.04, 1 GHz). Rust 1.100.1 Windows GNU, GE-Proton11-16, VKD3D-Proton and isolated Xvfb were used. Native Windows remains untested.

The application passed Windows GNU checks with the feature on and off, plus an enabled release build. Five portable Rust tests and ten Python tests passed. The [16-pair reservation test](reservation_cost.rs) measured a [paired median](reservation-cost.tsv) of 5.98 ns extra for uncontended locking in the synthetic CPU loop. This excludes command recording, COM, driver work and query execution.

## Reproduce the fixtures

Run the portable tests and the Rust-to-Python formatting check from this directory. The two generated examples have a graphics p50 of 6 and 12 µs and a compute p50 of 1 µs in both arms.

```sh
python3 -B -m unittest -v
python3 prepare.py "$REPO" ./checks --portable
python3 -B dispatch_report.py checks/portable/authored-{a,b}.txt
```

For hardware checks, use a separate source directory and a DXC supporting shader model 6.0 and root signatures 1.1. Run each test in a fresh process on the chosen hardware adapter. On a cross build, configure Cargo's Windows runner and pass the Windows GNU target. The shell below assumes a Windows Rust target and Bash.

```sh
python3 prepare.py "$REPO" ./device-checks --hardware --dxc "$DXC"
unset LARP_GPU_TIMING LARP_CARD_TIMES
export LARP_LOG=info
for scenario in full overflow unavailable replay; do
    (cd device-checks && cargo test --locked -p larp-gpu --lib --features selected-dispatch-timing -- \
        --ignored --exact "cardzones::selected_dispatch::hardware_checks::$scenario" \
        --test-threads=1 --nocapture) > "$scenario.txt" 2>&1 || exit 1
    python3 -B verify_hardware.py "$scenario" "$scenario.txt" || exit 1
done
```

The verifier reads the production tracing records, checks dimensions and coverage at every close and retirement, and compares each capture to itself to exercise the reporting rules. Only the complete case permits all 48 queue-and-shape comparisons. Keep raw captures local.

AI-assisted.
