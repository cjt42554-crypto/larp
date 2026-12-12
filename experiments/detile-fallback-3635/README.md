# Finish texture detiling after a worker fails to start

A 2,048 × 2,048 RGBA8 texture entered the parallel path added by
[#3635](https://github.com/larpcity/larp/commit/a23390a73bc1979372153fa07c03b2bf42cabffa).
On Linux the original code panicked at `Scope::spawn` when the operating
system returned `EAGAIN`. The ordinary control verified every pixel.
The [candidate](https://github.com/cjt42554-crypto/larp/commit/0a18f261cd83c49ac95f87bccee55f5c8648e3fc)
completes that same copy on the calling thread under the limit.

[Patch](detile-spawn-fallback-tiny.patch) · [Input and pixel check](spawn-pressure.rs)
· [Failure injection](spawn-probe.rs) · [Additional layouts](band-edges.rs)

## What changes

`Builder::spawn_scoped` returns an error if the operating system refuses
the helper. The scope returns the first unassigned unit and joins the
helpers it already started. After their permits are returned, the caller
processes only the remaining units using the same row-copy routine.
Success returns the end index, leaving no fallback work. The existing
budget and normal band boundaries stay intact. A panic inside a running
worker still propagates from the scope. Cache impact is NONE.

## Replay

This kit uses public source revision `623fb733f559d062fee7aa4575b004fd2f773b86`.
Run with a local Git clone, Python 3 and Rust. The observed toolchain was
Rust 1.100.1 on a Ryzen 9 9955HX running Linux. Each command creates and
discards its own temporary source export.

```bash
python3 replay-tiny.py --repo /path/to/larp
```

For an actual operating-system rejection, use an unprivileged Linux
account, util-linux `prlimit` and at least two available CPUs. This adds
a control and a child with a per-process resource limit before and after
the change. The parent process and shell keep their existing limits.

```bash
python3 replay-tiny.py --repo /path/to/larp --pressure
```

| Synthetic check | Result |
| --- | --- |
| Original implementation, no limit | All 4,194,304 pixels matched |
| Original implementation, child with no helper available | Worker creation panicked, exit 101 |
| Candidate, both conditions | All 4,194,304 pixels matched in each run |
| Candidate formats suite on Linux | 88 passed, 6 ignored |
| Candidate formats suite, Windows GNU under GE-Proton11-16 | 88 passed, 6 ignored |
| BC1, odd BC7 array slice, pitched volume, streamed mip | 4 passed |
| Forced failure starting worker 1, 2 or 3 | 3 passed |
| Mutation that restarts the entire copy | Worker 1 passed, worker 2 and worker 3 failed |

The forced failures are confined to a second, instrumented source export.
They verify exactly one visit per unit, already-started work completed
before fallback, pixel bytes and padding, and recovery of all three permits
for the next copy. The final two failures are intentional controls. The
replay exits successfully only if those checks detect repeated work.

The two library suites also ran via `cargo test --locked -p larp-formats --lib`,
adding `--target x86_64-pc-windows-gnu` and an isolated Wine runner for
the second. The operating-system refusal was measured on Linux. Native
Windows thread pressure, in-title frequency and frame times were not tested.
No title data, logs or binaries are included. AI-assisted.
