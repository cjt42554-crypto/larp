# XMA AVX2 integration A/B for larp #2818

The three Linux release binaries share larp main
`1243a7b09f00129114726d15fea8db49b944b666`, the Cargo lockfile, the
native `tools/audio-tests` harness, and the same local benchmark module.
The AVX2 variant applies the exact diff from [PR #2818](https://github.com/larpcity/larp/pull/2818)
head `cd4f29ad810f466b82aaa2b4102bf3c6148000fc`. It applied cleanly
and produced the exact head's `xma.rs` blob
`efb6bdc275b5d452b4f6bbd61fe9c3ee81783013`. The portable scalar variant
applies only the `to_i16` change in `portable.diff`.

AVX2 dispatch uses Rust's runtime hardware detection on x86-64 and is
automatic for the fixture's block sizes. GDB verified real calls to
`window_overlap_avx2` and `push_pcm_mono_avx2` from the mono workload.
The eight-voice stereo workload invoked `window_overlap_avx2` and
`push_pcm_stereo_avx2`. Those checks used the same optimized executable
as the timing run. The debugger was used outside the timing run.

## Correctness

Production `Xma::pump` runs `step` and `decode` and publishes PCM into
each voice's output ring. All 26 per-voice captures matched byte-for-byte
across all three implementations and across the two ring capacities.
`results/pcm.tsv` records exact hashes and counts. Those hashes also
match the earlier cursor benchmark's fixture readbacks. Every play
checks the expected decoded frame and published block counts and zero
decode errors.

The mono inputs are in-tree synthetic silence; the stereo inputs are
independently FFmpeg-validated synthetic XMA2 frames with nonzero
coefficients. The stereo scenarios include two different inputs in
each double-buffered voice, a finite loop with partial subframes and
eight distinct contexts scheduled together. These workloads exercise
decoder and ring computation. Actual title playback and other
concurrent work are outside the experiment.

The exact PR's AVX2 PCM quantizer and the small portable control were each checked against the scalar function for **all 4,294,967,296 binary32 encodings** under the default floating-point environment on this host. Each comparison matched. For the AVX2 check, append `quantization/avx2-check.rs` to the patched crate's `src/xma.rs` in a disposable checkout and run `cargo test --release -p larp-formats all_binary32_pcm_inputs_match_scalar -- --ignored --nocapture`. For the portable control, compile `quantization/exhaustive.rs` with `rustc -O`. The control reuses the PR author's predecessor-of-0.5 rounding observation and the ordinary Rust saturating integer cast. It changes only sample conversion, leaving the baseline overlap implementation in place. [AVX2 check](quantization/exhaustive-kernel.log) · [Portable control](quantization/exhaustive.log)

## Timing

Ubuntu 26.04.1 on Ryzen 9 9955HX with Rust 1.99.1 and LLVM 23.1.1.
Each process was pinned to logical CPU 8. For every scenario and ring
size the 12 matched groups use each possible ordering of the three
variants twice. Each group member measures eight playbacks after
warmup. The benchmark measures wall and thread CPU inside the
production pump calls. The simulated reader drains the ring outside
those calls. Empty control probes cost about 20 ns wall and 130 ns
thread CPU, and the adjusted CPU figures subtract the latter cost.

The table shows median wall p95 per pump and paired median adjusted
thread CPU changes from main. A two-block stereo tick publishes up
to 2.667 ms of PCM per voice.

| Workload | Ring blocks | Wall p95 µs main / AVX2 / portable | AVX2 CPU | Portable CPU |
| --- | ---: | ---: | ---: | ---: |
| Silent mono, 6 frames per packet | 2 | 1.193 / 0.371 / 0.882 | −62.20% | −23.63% |
| Silent mono, 60 frames per packet | 2 | 1.282 / 0.461 / 0.972 | −59.86% | −22.75% |
| Stereo sequential, 6 frames per packet | 2 | 4.568 / 2.986 / 3.707 | −31.13% | −16.84% |
| Stereo sequential, 29 frames per packet | 2 | 4.599 / 3.025 / 3.747 | −30.99% | −16.66% |
| Stereo double buffer with loop | 2 | 4.579 / 2.996 / 3.717 | −31.19% | −16.85% |
| Eight stereo voices with double buffers | 2 | 36.057 / 23.389 / 28.889 | −32.32% | −18.24% |
| Eight stereo voices with double buffers | 31 | 154.429 / 104.085 / 126.582 | −33.02% | −18.57% |

For eight stereo voices with two blocks, adjusted average thread CPU
was 9.723 / 6.583 / 7.939 µs per tick. The adjusted CPU change for
AVX2 had first and third quartiles of −32.39% and −32.10%, and the
portable change −18.36% and −18.21%. Across all of the nonzero stereo
workloads and both ring capacities the direct paired AVX2 advantage
over portable was 17.09% to 18.01% of thread CPU.

## Reproduce

Run from this directory on Linux x86-64. Use CPU affinity appropriate
to the host. The Hex fixtures are generated input data.

```bash
python3 - <<'PY'
from pathlib import Path
for stem in ("stereo-frame-valid", "stereo-inverted-valid"):
    data = bytes.fromhex(Path(f"{stem}.hex").read_text())
    assert len(data) == 69 and (data[0] << 7 | data[1] >> 1) == 546
    Path(f"{stem}.bin").write_bytes(data)
PY
bash build.sh
python3 measure.py --variants baseline avx2 portable --cpu 8 \
  --pairs 12 --rounds 8 --rings 2 31 --out /tmp/avx2-voice-repeat
```

To prove dispatch separately from timings:

```bash
for workload in mono60 stereo-8; do
  VOICEBENCH_CASE="$workload" VOICEBENCH_FRAMES="$PWD" \
    VOICEBENCH_ROUNDS=1 VOICEBENCH_RING_BLOCKS=2 \
    taskset -c 8 gdb -q -nx -batch -x dispatch.gdb --args ./voicebench-avx2 \
    --exact audio::voicebench::xma_voice_integration_bench --ignored --nocapture --test-threads=1
done
```

`results/timings.jsonl` preserves each sample including its group and
execution order. `results/summary.tsv` contains both candidates'
statistics against main for all 12 scenario-and-ring combinations.
`benchmark.sha256` identifies the measured binaries, source fixture and
input bytes.
