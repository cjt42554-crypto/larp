# XMA wait policy for an inactive partition

`xma-idle-only-inactive.patch` applies to `3535caa608a11ef59cd2a14df3d3b118c0566f84`, the tested head of #2458. It reuses the initial partition scan to choose the wait. The decoder calls `park()` only when that scan found no enabled slot. An `ACTIVE` or `DRAINED` slot keeps the existing 2 ms wake-up deadline. In diagnostics builds worker zero also keeps the 2 ms deadline because it reports voices from both partitions. The existing idle pacing fixture disables each warmed voice before its idle phase, so both partitions can take the new wait. [PR #2458](https://github.com/larpcity/larp/pull/2458)

## Wake and lifetime reasoning

- The decoder's initial scan skips an `INACTIVE` slot. The title can update the shared context words. An inactive Rust slot becomes `ACTIVE` through an enable command. `Xma::enable` stores `ACTIVE` with `Release` after creating the voice, then wakes the owner selected by the actual worker count. A worker scans those states with `Acquire`. [Enable and partition scan at the pinned head](https://github.com/larpcity/larp/blob/3535caa608a11ef59cd2a14df3d3b118c0566f84/crates/larp-hle/src/modules/audio.rs#L827-L987)
- A `DRAINED` voice can receive input through a direct guest write to the input-valid bits. A still-enabled `ACTIVE` voice can also observe ring and input words without a host wake. The scan's result is captured before the work list drains, so both cases stay timed even when the pass made no PCM progress. [Drained-state handling and refill](https://github.com/larpcity/larp/blob/3535caa608a11ef59cd2a14df3d3b118c0566f84/crates/larp-hle/src/modules/audio.rs#L963-L987)
- The worker clears dirty before scanning and then registers its pending park before rechecking dirty. The matching sequentially consistent operations ensure that a racing notification either exposes dirty to that recheck or sees the worker registered and claims the wake. If the notifier arrives between the check and `park`, the token survives until the worker consumes it. The worker loops and rescans after a spurious return. [Rust thread park contract](https://doc.rust-lang.org/std/thread/fn.park.html)
- The `XMA` read guard ends before the wait. Allocation creates only inactive slots and release replaces the generation with the empty state before freeing the arrays. The workers live for the process. The next generation's enable command publishes and wakes through the same owner mapping. The first enable starts the workers, and partial spawn failure retains the upstream single-worker assignment. [Context allocation and release](https://github.com/larpcity/larp/blob/3535caa608a11ef59cd2a14df3d3b118c0566f84/crates/larp-hle/src/modules/audio.rs#L478-L527)

## Reproduce with the native audio harness

Use separate disposable exports of the pinned commit and separate Cargo target directories. Apply `xma-idle-only-inactive.patch` to the candidate. `xma-idle-lifecycle-smoke.patch` is an optional test-only addition for both the control and candidate. It runs the actual decoder workers through three context-array allocations on alternating slot owners. In each allocation the worker must execute two empty scans of the watched array in `DRAINED`. This rules out a refill covered by the initial timer from an earlier `ACTIVE` pass. The test then sets the input-valid bit directly, waits for ring publication, and checks that the authored silence replaced the initial nonzero bytes. Context release precedes reuse of the buffers.

From each export, run the standalone test crate. The recorded run used native Linux x86-64, Rust 1.100.1, and CPUs 25–27 for the stock and policy builds. The revised optional lifecycle runs used CPUs 12–15. Use a different affinity only when the host requires it. The commands clear the XMA dump option.

```sh
env -u LARP_XMA_DUMP -u LARP_AUDIO_LOCK CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0 \
  taskset -c 16-18 cargo +1.100.1 test --locked -j 2 \
  --manifest-path tools/audio-tests/Cargo.toml --lib -- --test-threads=1

env -u LARP_XMA_DUMP -u LARP_AUDIO_LOCK CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0 LARP_VOICE_LOG=1 \
  taskset -c 16-18 cargo +1.100.1 test --locked -j 2 \
  --manifest-path tools/audio-tests/Cargo.toml --lib --features diagnostics -- --test-threads=1
```

For a small export, keep the root Cargo manifests, `crates/larp-formats`, `crates/larp-hle/src/modules/audio.rs`, and `tools/audio-tests`. Limit `workspace.members` in that export to `crates/larp-formats`. The standalone harness imports the original audio module and the real codec.

## Functional checks

The control and [inactive-only change](https://github.com/cjt42554-crypto/larp/commit/b7c553058408515deb1ae5546ba3ee0a9ac9100e) use identical input. The candidate changes one Rust module, +102/−9 lines including tests, with no new environment switch, allocation, lock, or second scan. The only added calls in the worker select its park policy. The lifecycle test is a separate harness patch. Cache: NONE.

| Source | Normal | With the optional lifecycle check |
| --- | ---: | ---: |
| PR head at `3535caa6` | 27 | 28 |
| Head with the policy | 29 | 30 |
| Trial merge of main `6bf24d1f` with that head | 30 | — |
| Trial merge with the policy | 32 | 33 |

Each cell passed on native Linux in the standalone harness with and without diagnostics, and as part of the Windows GNU `larp-hle` module tests through GE-Proton11-16. The Wine runs used the ordinary build without diagnostics. The merged object is a local merge tree, generated by Git without committing to main. Reproduce it in a clone with both objects with the following command.

```sh
git merge-tree --write-tree --name-only 6bf24d1fb2da9621ddd9af4710727e5f2d2781ae 3535caa608a11ef59cd2a14df3d3b118c0566f84
# The first output line was 224873eec900696e41a30a1d3e755596e57258ef.
```

In a full, separate export with the selected patches, build with `cargo +1.100.1 test --locked -p larp-hle --lib --target x86_64-pc-windows-gnu --no-run`, then give the resulting test executable `--test-threads=1 modules::audio::`. The measured builds used no incrementals and disabled test profile debug symbols. [Native runs](native-tests.tsv) · [Windows GNU runs](wine-tests.tsv) · [Matching test names](test-names.tsv)

The wake test forces an early notification and a notification between the clean check and the indefinite park. The separate lifecycle check covers direct input-valid writes and context reuse. The original version of that smoke could miss a broken drained policy when input arrived before the first timer expired. The two-pass check catches that mutation. It uses a test-only count for the watched context array. The five-second deadlines guard progress. No latency threshold is part of the functional assertion.

The isolated wake and lifecycle tests each passed in 128 fresh native processes. Three deliberate mistakes failed their expected assertions. The mutations force a fixed timer, omit the wake token, or stop polling drained voices. From this directory, reproduce the [challenge results](challenges.tsv) on Linux with a populated offline Cargo cache.

```sh
python3 -B challenge.py /path/to/larp > repeated.tsv
cmp challenges.tsv repeated.tsv
```

## Idle and active resource measurements

Each entry covers six matched head versus head-plus-policy pairs, with alternating order. There are 16 warmed synthetic voices and a 12-block ring per voice. Idle disables all 16 before the phase. Each active workload requests four blocks per voice on 400 ticks. Both environments delivered all 1,843,200 requested blocks across these 96 processes. Observations are specific to this machine and synthetic workload.

| Placement | Linux process CPU ms | Linux decoder voluntary context switches, smaller / larger | Wine process CPU ms |
| --- | ---: | ---: | ---: |
| All disabled | 23.771 → 0.023 | 2,070.5 / 2,073 → 1 / 1 | 20 → 0 |
| Balanced | 96.818 → 96.482 | 2,399.5 / 2,400 → 2,400 / 2,400 | 100 → 100 |
| Even only | 87.036 → 76.714 | 2,071.5 / 2,399 → 0 / 2,399 | 85 → 80 |
| Odd only | 89.856 → 77.297 | 2,070.5 / 2,400 → 0 / 2,399.5 | 80 → 80 |

Medians cover about 4.267 seconds per process. The Wine process CPU readings moved in increments of 10 ms. Zero is below this counter's useful resolution. Linux takes two snapshots of the process's own decoder threads outside the timed phase and reports the sorted pair of changes in voluntary context switches. Thread names are truncated, so the counts cannot identify the owner. These counts include any voluntary descheduling, and reveal neither exact timer wake counts nor power consumption. [Per-trial Linux](linux/samples.tsv) · [Per-trial Wine](wine/samples.tsv) · [Paired table](summary.tsv)

The balanced workload keeps both timers active. Its Linux paired CPU difference ranged in both directions. [Separate activation measurements](../resume/README.md) check the delay when a fully inactive partition becomes active again. Windows hardware scheduling, ThreadSanitizer and playback in a title remain unmeasured.

```sh
python3 -B build-idle.py ../kit /path/to/larp ./bin --offline
taskset -c 8-11 python3 -B measure-idle.py ../kit ./bin new-linux
python3 -B build-idle.py ../kit /path/to/larp ./bin --offline --target x86_64-pc-windows-gnu
taskset -c 8-11 xvfb-run -a python3 -B measure-idle.py ../kit ./bin new-wine --target x86_64-pc-windows-gnu --wine "$WINE"
python3 -B summarize.py > recomputed.tsv
cmp summary.tsv recomputed.tsv
```

The last two commands check the published samples against their receipts. For a new run, put the two output directories under a fresh parent as `linux` and `wine` and run `summarize.py --home PARENT --receipts ./bin --raw`. That also verifies every executable hash and re-reads the process logs.
