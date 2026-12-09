# XMA2 packet cursor through the Voice worker

This synthetic integration benchmark compares main `1bbec0a446d84ba36a2e0188c6ca087e0955fab9` with the same revision plus the exact diff from PR #3828 head `53044c281021576b3e47420936852f293a85336c`. It exercises LarpCity's audio worker on Linux x86-64. The inputs contain generated audio. [Upstream PR #3828](https://github.com/larpcity/larp/pull/3828)

## Results

The cursor saved measurable time on dense packets. For eight concurrent non-silent stereo voices with buffer switching, the average absolute CPU saving was small and p95 refill latency showed no improvement on either tested core. A decision about in-game audio stutter still needs a busy-scene profile.

| CPU 8 workload, 2-block ring unless specified | Mean thread CPU per pump, baseline → cursor (µs)¹ | Median paired change¹ | Wall p95, baseline → cursor (µs) |
|---|---:|---:|---:|
| One silent mono voice, 60 frames per packet | 0.689 → 0.667 | −3.23% | 1.273 → 1.202 |
| One stereo voice, 29 frames per packet | 1.271 → 1.255 | −1.44% | 4.619 → 4.553 |
| One stereo voice with looping and buffer switch | 1.270 → 1.256 | −0.99% | 4.604 → 4.564 |
| Eight stereo voices with buffer switching | 9.760 → 9.728 | −0.33% | 36.072 → 36.132 |
| One stereo voice, 29 frames per packet, 31-block ring | 18.822 → 18.193 | −3.22% | 19.567 → 18.990 |
| Eight stereo voices with buffer switching, 31-block ring | 146.473 → 146.074 | −0.06% | 155.282 → 155.328 |

¹ CPU values are medians of each version's per-run means after subtracting the measured empty-clock overhead. The percentage column is the median of ten within-pair changes. These two summaries can give slightly different percentages. Wall p95 is the median across runs of each run's p95.

Repeating the two-block test on physical core 11 gave 9.820 → 9.801 µs average thread CPU for eight voices (paired median −0.21%) and 36.282 → 36.388 µs wall p95. Different ring sizes change how much work one pump can do. The reader advances the output ring after each pump; the measurements exclude reader code and host mixer scheduling. [Core 8](results/cpu8/summary.tsv) · [Core 11](results/cpu11/summary.tsv)

## Workload and verification

- `tools/audio-tests` imports the production `audio.rs` and codec. The added fixture calls the regular `Xma::enable`, `Xma::pump`, voice decoder and output-ring publication paths. PCM readback and hash verification run outside the timed section. The test asserts zero rejected frames, complete progress and correct output sizes. It checks 6 cases at 2 ring depths. A separate run captures and compares the entire PCM stream for each voice. The PR and baseline were byte-identical across all 26 per-voice comparisons, including finite loops and ping-pong buffers. [PCM digests](results/cpu8/pcm.tsv)
- The two non-silent stereo payloads use the project's own stereo coefficient fixture and an inverted sign pattern, at 48 kHz. Each frame carries 544 coded bits, one padding bit and the more-frames flag. This exercises scale factors, coefficient decoding, the stereo transform, IMDCT and PCM output. In independently wrapped test streams, FFmpeg 7.0.2 decoded them with `-xerror`. After aligning stream startup by 576 stereo sample frames, the common PCM was byte-identical to LarpCity across the checked packet densities. These are synthetic signals. [Independent PCM comparisons](results/ffmpeg-pcm.csv)
- AMD Ryzen 9 9955HX, Ubuntu 26.04.1, Rust 1.99.1 release. CPUs 8 and 11 are distinct physical cores on the same CCD, with SMT siblings 24 and 27. Each binary was pinned to one CPU. Runs alternated baseline/cursor order across ten pairs with scenario order shuffled. Each timing process ran eight playbacks. Wall time uses Rust's monotonic clock and CPU time uses Linux `CLOCK_THREAD_CPUTIME_ID`. Raw samples include the empty-timer control. [Core 8 raw](results/cpu8/timings.jsonl) · [Core 11 raw](results/cpu11/timings.jsonl)
- Input, driver and mixer behavior in a running title can differ. The test drains published blocks synchronously and measures a local worker. It does not measure the operating-system audio callback, player-visible stutter, or a busy scene in the game.

## Reproduce

Use Linux x86-64 with Rust, Git, Python 3, `rg`, `jq` and `taskset`. Run from this directory. The build script uses disposable `baseline/` and `cursor/` checkouts. An optional first argument supplies a local Git repository that contains the pinned base. Set `VOICEBENCH_RUST_BIN` if a specific toolchain's binary directory is needed.

```sh
python3 make_frames.py --verify-ffmpeg
bash build.sh
python3 measure.py --cpu 8 --pairs 10 --rounds 8 --rings 2 31 --out /tmp/xma-core8
python3 measure.py --cpu 11 --pairs 10 --rounds 8 --rings 2 --out /tmp/xma-core11
```

Choose CPUs available to the process and new output directories for each run. The PCM verification temporarily writes the full decoded output there. The source of the cursor change is attributed to the original PR author in the [upstream diff](https://github.com/larpcity/larp/pull/3828/files).
