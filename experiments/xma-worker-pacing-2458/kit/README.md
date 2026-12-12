# Synthetic asynchronous XMA worker probe for PR 2458

The probe drives the HLE audio module through its XMA context allocation and command handlers. The production decoder threads fill production APU output rings while a synthetic consumer requests PCM blocks. It needs a local Git clone containing both commits, Rust and Python 3.12 or newer. The included fixture encodes a 64-sample-period sine at amplitude 0.625 using the `mono_frames` test encoder at `145c11692b41ed418526c09f40c88cd2551d57ca`.

| Arm | Commit | Worker behavior |
| --- | --- | --- |
| `base` | `0605797f0bc087caba53f2f2488270c45a0731d1` | Common base with one decoder worker |
| `head` | `3535caa608a11ef59cd2a14df3d3b118c0566f84` | Reviewed head with two decoder workers and slot parity ownership |

The `plain` build keeps the upstream `audio.rs` bytes intact and appends the driver module declaration. `build.py` enforces this check. The `latency` build attaches two observer calls at the same source anchors in both arms. These are audio-only binaries compiled using the repository's standalone export shim. Each build receipt records the upstream source, harness and fixture hashes, resolved dependency lock hash, Rust version and binary hash. Git extracts and build products live in a temporary directory during each build.

## Build and run on Linux

Run these commands from this directory. Set the repository and output paths for the local checkout.

```sh
python3 -B build.py /path/to/larp ./bin
python3 -B build.py /path/to/larp ./bin --latency
python3 -B matrix.py ./bin ./smoke-plain --smoke
python3 -B matrix.py ./bin ./smoke-latency --smoke --kind latency
```

Use `--offline` on either build once the dependency cache is populated. Optionally wrap each run in `taskset` or the host's affinity mechanism. Keep the CPU set, compiler flags and process environment equal across arms. Give the two-worker arm access to at least two physical cores when measuring parallel scheduling.

## Build and run on Windows

The audio-only probe also has a Windows runtime implementation for the counters. With the Rust Windows GNU target and a compatible link toolchain available, either build natively or cross-compile and copy the resulting binaries and their receipts to the Windows host.

```powershell
python -B build.py C:\path\to\larp .\bin --target x86_64-pc-windows-gnu
python -B build.py C:\path\to\larp .\bin --target x86_64-pc-windows-gnu --latency
python -B matrix.py .\bin .\smoke-win-plain --target x86_64-pc-windows-gnu --smoke
python -B matrix.py .\bin .\smoke-win-latency --target x86_64-pc-windows-gnu --smoke --kind latency
```

The run line includes the effective `LARP_AUDIO_LOCK` switch and the requested Windows `LARP_XMA_PRIORITY` level. Keep both consistent across arms. With an otherwise empty environment, the probe uses unlocked audio pages and requests above-normal decoder priority on Windows, following upstream defaults. A run checks that the expected number of worker threads started and remained present. The latency build also checks the name and slot ownership of each producer thread.

## Workloads and checks

| Scenario | Occupied slots | Consumer behavior |
| --- | --- | --- |
| `idle` | Consecutive slots during prefill | Disable the warmed voices and sleep for the measurement window with the decoder pool still running. |
| `balanced` | Consecutive slots during measurement | Drive both slot parities evenly when the voice count is even. The smoke matrix also includes one voice on a one-block ring. |
| `even` | Even slots during measurement | Submit the same total demand to the same number of voices, concentrated on worker 0 at the head. |
| `odd` | Odd slots during measurement | Repeat the concentrated workload on worker 1 at the head. |
| `starved` | Consecutive slots during prefill | Disable the warmed voices and keep requesting blocks. The exact initial ring capacity must drain, then the simulated consumer must observe the remaining deficit. |

Each case allocates twice as many contexts as voices and gives every voice independent input and output storage. The packet uses the XMA context's infinite loop over all four subframes at 48 kHz mono. The harness fills the rings before starting any timers and compares the first `min(ring, 8)` PCM blocks for each voice byte-for-byte against a direct decode of the authored frame. It checks decoder errors, final read offsets and `published = delivered + remaining`. The smoke control uses a five-block ring and two-block requests so the run must include a partial read followed by completely empty reads.

The synthetic playback clock requests `batch × 128` samples per voice per tick. Deadlines are computed from the phase start with integer nanosecond arithmetic at 48 kHz. `period-us` overrides the interval for a separately identified stress scenario. At each actual dispatch, the consumer rotates the first slot served and reads each slot's write, read and writable words under that slot's ring lock. An equal write and read position represents either a full or an empty ring depending on the writable bit. The request advances by `min(demand, observed_available)` through the production `ADVANCE_XMA_READ` handler, with zero advances omitted. Only the consumer changes the read index, so a producer publication between observation and command cannot invalidate a read. The observer counts demand shortages at that snapshot. Upstream's `Taken.partial_takes` is a command-size statistic and is independent of these shortages.

## Measurements

- **CPU** is phase process CPU time between the two clock readings, including the driver and all decoder workers. Linux uses `CLOCK_PROCESS_CPUTIME_ID`. Windows uses process kernel plus user time from `GetProcessTimes`. Percent is CPU time divided by phase wall time, with 100% corresponding to one fully occupied logical CPU.
- **Memory** reports resident bytes or Windows working set at both ends of the phase. The lifetime peak includes process startup and voice prefill. Ring and thread memory are included in the same process.
- **Ring shortages** report missing blocks, the number of slot requests with a shortfall and the number of ticks in which any slot had a shortfall. The final ring and decoder counters are checked after the phase while a worker may still complete an outstanding refill.
- **Decode to ring** measures elapsed time from just before `Decoder::decode` on the actual worker to the return from `publish` for that frame's first PCM block. The selected fixture emits four complete blocks per frame with no skip. The observer associates events with the same ring buffer and worker, and includes samples whose start and publication both fall inside the phase. P50 and P95 use nearest rank. The fixed per-slot collector records every sample within the configured budget. Use the plain binaries for resource and shortage comparisons, and compare these latency percentiles between the latency binaries.
- **Dispatch lateness** reports the actual first slot dispatch against scheduled time. Late wakes retain their original absolute schedule, so catch-up ticks can bunch together. A nominal interval is a playback-model target. The consumer runs in host userspace and the phase logs show how closely the host keeps that schedule.

These measurements cover the asynchronous XMA decoder and its APU ring handoff under authored input. Decode-to-ring excludes time waiting for the worker to start that decode, other PCM blocks in the same frame, output mixing and the audio device. The workload omits title behavior, graphics load and the host playback backend. The base-to-head effect includes worker partitioning and wake behavior together. Treat smoke runs as validation of the instrumentation and controls.

The initial native Linux validation is recorded in [SMOKE.md](SMOKE.md).

## Paired comparisons

`matrix.py` starts fresh processes and alternates `base→head` and `head→base` by round for each selected case. It retains individual stdout logs and a `summary.tsv`, rechecks the aggregate demand accounting, and recomputes latency percentiles from raw frame rows. For an example with a larger steady-state budget, run the following commands under the same affinity and conditions. On Windows add `--target x86_64-pc-windows-gnu` to the two matrix commands.

```sh
python3 -B matrix.py ./bin ./plain --rounds 6 --ticks 1500 --voices 16 --ring 16 --batch 8
python3 -B matrix.py ./bin ./latency --kind latency --rounds 6 --ticks 1500 --voices 16 --ring 16 --batch 8 --scenarios balanced even odd
```

Report paired trial summaries with the number of repetitions, voice count, slot distribution, ring depth, batch, period, host, CPU affinity and decoder priority setting. The raw latency rows can support a percentile check for a direct run as well.

```sh
./bin/head-plain-host balanced 1500 16 16 8
XMA_PROBE_RAW=1 ./bin/head-latency-host even 1500 16 16 8
```
