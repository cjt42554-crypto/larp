# XMA enable to first PCM

This probe compares `3535caa608a11ef59cd2a14df3d3b118c0566f84` with the same commit plus [the inactive-only patch](../idle/xma-idle-only-inactive.patch). The builder checks the candidate's `cdb6f39f09ea97fd00ce481584d305b3bae0741e56e921a9840ea7c28ad5740a` digest. It reuses the XMA pacing kit's authored mono frame, APU allocation, ring validation and standalone build shim. It builds each arm serially from a disposable Git archive with the compiler and dependencies available offline.

## What is measured

The interval starts immediately before the production `ENABLE_XMA` handler and ends immediately after the decoder returns from the first ring publication. The probe timestamps that return before taking its own lock. It records handler duration separately and marks publications that occur before the handler returns. The interval covers enable handling, worker scheduling, decoding and ring publication. It has no host mixer, output-device or playback latency component.

| Stage | Workload |
| --- | --- |
| `cold-first` | The first enable of a fresh test process. Includes lazy startup of the decoder pool. |
| `prime-other` | An independent priming command on the other owner. Checks that both real decoder threads can publish. |
| `warm-first` | The first enable of the measured slots in a pre-warmed pool after an all-inactive idle interval. |
| `resume` | Disable and re-enable the same measured slots after another all-inactive interval. |

Each warm batch enables two slots. `balanced` selects one slot per worker, and `even` and `odd` select two slots of a single owner. The driver reverses command order on alternate batches and varies the requested idle interval with the same fixed schedule on both arms. A slot is reset before reuse, so each enable creates a fresh voice through the production handler. The pre-warmed state belongs to the worker pool.

## Causal checks

Each activation is armed with a distinct batch epoch on an independent one-block ring. The driver verifies inactive slots, resets the context words and seeds the ring with a byte pattern distinct from the decoded reference. The publish hook records one event for that exact ring, epoch and named owner. Both owners must produce real data in each process. The driver validates zero prior reads, the full ring and the authored PCM prefix against independent direct decoding. A stale ring, wrong owner, duplicate or unarmed event, or publication before the matching enable fails the probe.

The main thread submits the enable commands, then blocks on a channel. The last publisher signals the completed batch once, after recording its timestamp. There is no pump call, ring reading, or progress polling during the timed wait. Recording the first publication can still add a small amount of observer work ahead of a later publication on the same worker. Both arms run the same observer.

The separate `--audit` builds also count real calls to `Thread::unpark` from the registered-waiter branch. This confirms which workers had a claimed park when notified, permitting zero claims if a worker was already running. It does not reveal whether the thread had entered the kernel wait or partition the latency into scheduler and decoder components. Compare latency using the ordinary builds. The audit mode emits per-batch claims and the runner omits latency summaries for that mode.

## Reproduce

Use Python 3.12 or newer, Git, the existing XMA pacing kit, and a local larp object database containing the pinned commit. Set `rustup` to the preinstalled Rust 1.100.1 directory. Cargo dependencies must already be cached. Use the same CPU affinity for the two arms. Supply distinct output directories for each experiment.

```sh
kit=../kit
repo=/path/to/larp
rustup="$RUSTUP_HOME"

python3 -B build-resume.py "$kit" "$repo" ./bin --rustup-home "$rustup"
python3 -B run-resume.py ./bin ./linux-smoke --rounds 2 --cycles 4 --idle-ms 20

python3 -B build-resume.py "$kit" "$repo" ./bin --rustup-home "$rustup" --audit
python3 -B run-resume.py ./bin ./linux-audit --rounds 2 --cycles 4 --idle-ms 20 --audit
```

The runner alternates the process order by repetition, validates binary hashes and checks the activation count and slot sequence. It writes `samples.tsv` with per-slot timing, phase and command order. Ordinary runs also have `summary.tsv` with nearest-rank percentiles. Audit runs add `wake-audit.tsv`. Cold-start and warm distributions have separate stage labels. Smoke percentiles show that the outputs are populated. They are too small to quantify a latency change.

For a Windows GNU build, add `--target x86_64-pc-windows-gnu` in an environment with the existing MinGW linker configuration and Rust target. On Windows, pass the same target to `run-resume.py` or invoke a built executable directly with `balanced 4 20`, `even 4 20` or `odd 4 20`. For Wine on Linux, also give the runner `--wine "$WINE"` with the path to the Wine executable.

## Native Linux smoke

Each mode passed 120 checked activations in 12 processes on CPUs 20–22. In the separate audit, each arm recorded eight warm batches per placement. Every balanced batch claimed one park on each worker. Every even or odd batch claimed one park only on its assigned worker. Both arms decoded the same verified PCM. [Initial coverage](smoke-coverage.tsv) was collected before moving CPU selection to the caller and adding a Wine runner. The probe source was unchanged.

## Full paired measurements

The two complete series each include 9,792 activation observations and 1,248 separate wake-audit observations. Every activation had the expected PCM. The table gives median within-pair changes in the 95th percentile of repeated warm resume time, in microseconds, rounded to one decimal. A positive value means slower delivery after enabling a previously inactive partition.

| Target | Series | Balanced | Even only | Odd only |
| --- | --- | ---: | ---: | ---: |
| Linux | First | +10.1 | +15.8 | +11.0 |
| Linux | Repeat | +6.8 | +11.2 | +10.3 |
| Windows GNU under Wine | First | +12.1 | +15.3 | +22.4 |
| Windows GNU under Wine | Repeat | +12.2 | +37.9 | +9.6 |

In both series the intended worker or workers claimed the wake. Single-owner placements had no claim by an unrelated worker. Three repeat batches recorded two claims by the same targeted worker. A worker can run and park again in between two commands. Counts need not be exactly one. The earlier smoke paragraph describes only those smoke observations.

[First measurements](evidence/comparison.tsv) · [Second measurements](../replication/check-resume/comparison.tsv) · [Paired values and ranges](../review/evidence/reactivation.tsv) · [Claim multiplicity](../review/evidence/wake-claims.tsv)
