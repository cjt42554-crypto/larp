# XMA read-command to refill latency for PR 2458

This observer measures elapsed wall time from an actual `ADVANCE_XMA_READ` submission to publication of the first and last blocks that replace its accepted read. It runs on the same synthetic XMA voices, production decoder workers and APU output rings as the parallel probe. The source pins are the common base `0605797f0bc087caba53f2f2488270c45a0731d1` and reviewed head `3535caa608a11ef59cd2a14df3d3b118c0566f84`.

## Build and run

The first argument is the existing `../kit` source bundle, which supplies the simulator, API shims and synthetic fixture. The builder operates on temporary extracts and writes the additional `base-refill` and `head-refill` executables. The refill build receipt includes the upstream source, the base harness, the overlay and the generated driver fingerprints.

```sh
python3 -B build_refill.py ../kit /path/to/larp ./bin
python3 -B refill_matrix.py ../kit ./bin ./smoke --smoke
python3 -B refill_matrix.py ../kit ./bin ./trials \
  --rounds 6 --ticks 1500 --voices 16 --spec 4/4 --spec 12/4 --spec 1/1
```

The matrix alternates `base→head` and `head→base` by round. The default workloads distribute active slots evenly or keep them all on one parity, which selects one worker on the head. Add `--raw` for per-request and per-publication evidence. The smoke matrix enables it automatically. Logs are gzip-compressed in the runner. For a cross-built executable on Linux, supply the Windows target and add `--wine <wine-path>` to the matrix command. Each run includes the previous probe's PCM and ring checks, and raw runs also independently reconstruct all sample pairs and nearest-rank quantiles in Python.

With the Windows GNU Rust target and linker installed, pass `--target x86_64-pc-windows-gnu` to both scripts. This also names cross-compiled executables for transfer to a native Windows host. Use `--offline` for cached build dependencies. Use equal CPU affinity, build flags and priority settings within each pair. The basic `matrix` reports include phase CPU and memory as ancillary values. Use the plain probe for resource and shortage comparisons without observer overhead.

## Pairing and timing

1. Each slot starts with a fully primed ring of `R` blocks. The harness keeps one consumer and the upstream scheduler assigns one producer per slot. Each has a separate preallocated event vector.
2. At a demand tick the consumer snapshots the real read and write offsets and writable bit under the slot's actual lock. It accepts the lesser of the request and the observed available count. It captures `Instant` immediately before calling `xma_command(ADVANCE_XMA_READ, …)` for a nonzero accepted count. The interval includes the read command, including its lock acquisition and wake work, plus any time queued behind earlier vacancies. Zero accepted blocks do not enter the latency distribution and remain visible as shortages.
3. The actual worker logs each physical write block after the original `publish()` returns. The overlay adds this observation at the shared `step()` call site. There is one publication record per output block, including blocks built from PCM decoded on a prior scheduling pass.
4. With one-based ordinals, accepted block `i` releases one vacancy and its replacement is publication `R + i`. A later request may arrive while an earlier vacancy is still outstanding. Pairing by ordinal keeps those requests distinct. The checker validates the accepted count from the context words, the read offset across wraps, every physical write offset and the final published and consumed counts.
5. After the last timed demand, the harness stops sending requests and waits for every active ring to be full. Context release synchronizes with any last worker pass before the logs are read. All replacements for accepted active requests enter the same percentile denominator, including publications that occur in this tail. A timed-out refill fails the run. `tail_published_blocks`, `first_in_tail`, `last_in_tail` and `tail_last_publish_ns` identify activity after the consumer phase, with the final tail time relative to phase end.

`first_p50_ns` and `first_p95_ns` use the interval to a request's first replacement. `last_p50_ns` and `last_p95_ns` use the interval to its last replacement. Both measure the asynchronous ring path, including scheduler wake and queueing. Effects of publication observation and host preemption can enter the measurements. The measured path ends at the in-process APU ring. The four-block mono frame can be split across short requests, so a request may use remaining decoded PCM, perform a decode, or do both depending on alignment and ring depth.

There are two shortage controls. In the active `3/4` case, the three-block ring ensures requests for four blocks have a shortfall even if the ring is full. All accepted blocks still have real replacements. The frozen `starved` case disables warmed voices and drains their initial capacity. It reports accepted blocks with intentionally absent replacements as unpaired control data and gives `NA` for latency quantiles.

## Initial native smoke evidence

Rust 1.100.1 release builds ran on Linux under logical CPUs 16–18. The 22 short runs all passed checks including raw publication and request matching. Every four-voice case supplied 48 complete accepted requests in each arm. The `4/4` and `12/4` runs each paired 192 blocks, with 16 replacements published after the last demand. The `1/1` cases each paired 48 blocks, with four published after the last demand. First and last latency were identical per request in the one-block cases, as required.

Each active `3/4` arm accepted 72 of 96 demanded blocks. All 24 accepted requests were partial and paired, and six replacements were in the tail. Each frozen `5/2` arm delivered only its 10 prefilled blocks against 40 demanded, leaving six accepted requests deliberately unpaired with a refill. The run durations and nanosecond values are short functional observations. Repeated performance comparisons and native Windows measurements require their own trials.
