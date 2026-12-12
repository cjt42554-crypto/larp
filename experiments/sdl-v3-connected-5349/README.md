# SDL device discovery and sampling on Linux

[Requested retest of #5349](https://github.com/larpcity/larp/pull/5349#issuecomment-7621318102) comparing `5253e0d9898f222c5e3c325b6aac359e084ce7d5` with `596b57f742a9fedbb4d73c8509f622641192fd4f`. The head includes the follow-up enabling both gamepad-added and gamepad-remapped events. Both revisions use the same SDL 3.4.2 system library and the same production parent module. Timings refer to the two pinned revisions before any merge.

## Results

On both revisions, a virtual controller attached after tick 0 became visible at tick 1. The short press at ticks 2 through 6 was visible on all five samples. On an already-open controller, a one-tick press and release were sampled, the rumble callback received 1234/5678 then 0/0, and unplugging at tick 4 released the slot. A replacement filled it at tick 5. The adjacent slot stayed held. Remapping the first physical button of a virtual device changed A to B in the same slot. The new head consumed the remap notification and enabled exactly the five device notification types in the two inspected event ranges.

The programmable backend reproduced a failed enumeration at tick 8 followed by recovery at tick 9. It also delivered just one gamepad-added notification, failed the forced scan at tick 1 and verified success at tick 2 without another notification. Both versions sampled the new A press. With **both** add notifications deliberately discarded, the baseline opened the device at tick 1 and the head at tick 8. This fallback still permits a short press to end before discovery. Real elapsed time depends on scheduling and hardware event delivery.

- [SDL virtual device results on base](evidence/virtual-base.log) and [head](evidence/virtual-head.log)
- [Programmable scenarios on base](evidence/programmable-base.log) and [head](evidence/programmable-head.log)

## Thread CPU measurements

Each series used 24 alternating AB/BA pairs per controller count on CPU 31 of a Ryzen 9 9955HX. Each sample came from a fresh isolated process, warmed for 8,192 ticks and measured over 65,536 ticks via CLOCK_THREAD_CPUTIME_ID. Rust 1.100.1 with optimization enabled. A synthetic clock advances 1 ms per tick without sleeping. The independent repeat used freshly downloaded and hash-checked source files. Changes are medians of the paired percentages.

| Series | Pads | Base ns/tick | Head ns/tick | Change | Interquartile range | Base / head ns per standalone enumeration |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| First | 1 | 1743.101 | 1715.291 | −1.680% | −1.846% to −1.311% | 50.979 / 50.447 |
| First | 4 | 6573.323 | 6483.442 | −1.345% | −1.396% to −1.216% | 115.169 / 116.452 |
| Repeat | 1 | 1737.403 | 1707.461 | −1.658% | −1.908% to −1.421% | 50.754 / 50.081 |
| Repeat | 4 | 6578.801 | 6488.913 | −1.308% | −1.450% to −1.115% | 115.326 / 114.778 |

The enumeration column times a separate batch of 65,536 calls to the unmodified `Api::gamepads` wrapper, including SDL_GetGamepads, the ID copy and freeing each list. The tick batch runs first and uses ordinary SDL exports without per-call timing. A final untimed check of 2,048 ticks counts 2,048 → 256 enumerations, 2,048 updates on each build and identical input sampling. One device yields 30,720 button and 12,288 axis reads. Four yield 122,880 and 49,152. Eight transitions per toggled pad must match the packet counts.

[First raw pairs](evidence/cpu-samples.tsv) · [First summary](evidence/cpu-summary.tsv) · [Repeat raw pairs](evidence/repeat-samples.tsv) · [Repeat summary](evidence/repeat-summary.tsv)

The harness keeps the production SDL binding, tick, plug, state, snapshot and rumble methods. It substitutes a Linux symbol loader, a simulated monotonic clock and an isolated message pump. Bubblewrap excludes real input devices, session buses and display access. The recorded observations cover a virtual controller backend and a separate programmable failure backend. Physical USB and Bluetooth, motor response, the Windows message loop and gameplay frame times remain unmeasured.

## Separate integration check

A clean merge of the head with `e59310e272f0701ca7c26a5eef8dfa144844bf9e` hit two E0063 errors in the Nintendo hotplug test. Filling the fields with no-op event functions compiled, then failed when the combined Joy-Con pair should have filled slot 0. [Test-only commit d5e23006](https://github.com/cjt42554-crypto/larp/commit/d5e2300673de35321c8b0553820bf4d92a26509e) queues and consumes synthetic add/remove notifications when the list changes. The full larp-hle library test binary on Windows GNU under Wine and Xvfb completed with 586 passes, zero failures and nine ignored tests. This is a separate integration tree and changes no production code.

## Reproduce

Use Linux, Python 3, Rust with edition 2024, a C compiler, SDL 3.4.2 headers and runtime, GitHub CLI, bubblewrap with user namespaces and taskset. `SDL_TEST_HEADERS` is the directory containing `SDL3/SDL.h`. The synthetic-only programmable suite does not need the SDL runtime or bubblewrap. The default timing CPU is the highest available logical CPU. To select a different one after building, run `python3 benchmark.py capture --cpu N`.

```sh
bash verify.sh
bash fetch-sources.sh
bash run.sh programmable
export SDL_TEST_HEADERS=/path/to/include
bash run.sh virtual
bash run.sh timing
python3 benchmark.py summarize cpu-samples.tsv
```

AI-assisted test development and analysis.
