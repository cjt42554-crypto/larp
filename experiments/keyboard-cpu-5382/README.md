# Keyboard CPU comparison for PR #5382

A is main `729e24ee4269c150f6ce47afa50681c5b5a286a6`. B is the clean merge of that revision with [PR #5382](https://github.com/larpcity/larp/pull/5382) head `6b9cf2b7816a04e7fa8c9e7df006426efec61a0b`, tree `c4376d31e5f6ace66fb9428edb3ef5560babb16f`. Both binaries use the same source fixture, Rust 1.100.1 Windows GNU, Cargo's optimized test profile at opt-level 2 and no LTO.

[Results](RESULTS.md) covers client thread CPU and host key-query times. [A separate functional fixture](https://github.com/cjt42554-crypto/larp/tree/30a6b73596ee43c2a8882efe3d45ce767f08c9ab/experiments/f10-alt-enter) uses the same baseline and draft merge to test the F10 interaction in [#6153](https://github.com/larpcity/larp/issues/6153). It uses a separate build and does not contribute CPU samples.

To recompute the summary without Wine or a checkout, use Python 3 in this directory.

```sh
python3 analyze.py data/raw recalculated
diff -r data/summary recalculated
```

## Workload and clocks

The test calls the actual `gameinput::host::keys()` on one thread. Another thread owns two Win32 windows and uses the production title and presenter window procedures. Each sample starts after real focus is confirmed and 32 warm-up commands have completed. The runtime uses pad control mode and receives an isolated Wine prefix and Xvfb display. `SendInput` is limited to the fixture's checked foreground window.

Each arm samples 64 times at a nominal 125 Hz on both windows. The schedules include four cases.

- **Control** runs the same timers, pump and thread exchange with the actual key query skipped.
- **Idle** calls the real key query with no held keys or deliberate key messages.
- **Held** calls the real key query while Space, A, W and left Shift are held. The initial presses and final releases are outside the timed interval.
- **Movement** sends 16 alternating W press or release messages per 512 ms block, one every 32 ms. The window thread injects, translates and dispatches the real messages, and the poll thread verifies the expected held state. This is a fixed synthetic movement load.

The 16 pairs alternate order AB, BA, AB, BA. Window order also reverses every two pairs. Both client threads run on the same pinned logical CPU 29 and the fixture verifies their affinity. The collector runs away from CPU 29 when another CPU is available. Every role starts a fresh Wine prefix and display. Sibling and other desktop processes remain scheduled normally.

CPU time comes from the first field of the named client threads' Linux `schedstat` records. At both boundaries the client threads wait for the collector. A separate parked thread verifies the units and agrees with POSIX thread CPU time over measured work. Under this Wine build, the Win32 `GetThreadTimes` probe advanced in 10 ms steps. It is excluded from the reported CPU time. [Linux scheduler statistics](https://docs.kernel.org/scheduler/sched-stats.html#proc-pid-schedstat) · [Win32 GetThreadTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getthreadtimes) · [Wine 11 Linux thread clock](https://raw.githubusercontent.com/wine-mirror/wine/wine-11.0/dlls/ntdll/unix/thread.c)

The poll CPU column includes the key query and poll worker scheduling and bookkeeping. The window CPU column includes the injector, queue pump, dispatch and UI-side coordination. The combined column adds these two observed threads. No control values are subtracted. QPC-backed `Instant` separately measures elapsed time around the key-query body and around each delivered movement message's WndProc body. Its empty timing witness is recorded alongside the Windows clock probe. QPC results include preemption and its own timer overhead. The CPU and QPC tables describe different quantities. [Rust Instant implementation](https://doc.rust-lang.org/std/time/struct.Instant.html#underlying-system-calls)

The fixture omits actual rendering, the game, pad enumeration and the rest of `Hub::poll`. The CPU columns omit external Wine server and Xvfb CPU. The movement rate is a workload parameter, and the wall-clock tails concern input calls only. Any impact on game frame times or native Windows performance requires separate measurement.

## Reproduce

Dependencies include Git, Python 3, jq, Xvfb, Xauthority, xdpyinfo, Wine and MinGW-w64 POSIX. Set the toolchain paths. The Cargo cache must contain the locked dependencies for both revisions.

```sh
export LARP_SOURCE=/path/to/larp
export KEYBOARD_RUST_TOOLCHAIN=/path/to/rust-1.100.1
export KEYBOARD_MINGW_BIN=/path/to/mingw/bin
export DXC=/path/to/dxc
export WINE=/path/to/wine
export CPU=29

base=729e24ee4269c150f6ce47afa50681c5b5a286a6
draft=6b9cf2b7816a04e7fa8c9e7df006426efec61a0b
tree=$(git -C "$LARP_SOURCE" merge-tree --write-tree "$draft" "$base")
test "$tree" = c4376d31e5f6ace66fb9428edb3ef5560babb16f
mkdir src-A src-B scratch
git -C "$LARP_SOURCE" archive "$base" | tar -x -C src-A
git -C "$LARP_SOURCE" archive "$tree" | tar -x -C src-B
bash build.sh src-A build-A "$base"
bash build.sh src-B build-B "$tree"
python3 capture.py collect --base build-A/bin/witness.exe --head build-B/bin/witness.exe \
  --wine "$WINE" --scratch scratch --output new-data --cpu "$CPU" --pairs 16 --ticks 64
python3 analyze.py new-data new-summary
```

Use an available logical CPU for `CPU`. The test requires Linux scheduler and POSIX thread-clock counters. Build targets and temporary prefixes are cleaned after successful runs. The raw measurements are counters and durations without input event logs or local paths. [Recorded environment](environment.txt)

The summarizer requires complete pairs, the expected message count and valid clock receipts. CPU medians and p95 values use one normalized block average per paired role. The change column is the median of the individual paired percentages, with order-stratified medians and quartiles. Wall percentiles pool individual timings within each scenario and role and use nearest ranks. AI-assisted.
