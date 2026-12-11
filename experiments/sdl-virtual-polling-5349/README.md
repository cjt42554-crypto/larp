# Connected-controller replay for LarpCity #5349

The replay compares PR head `d8673117fe9e5e7a70d3dcaf6a85917713523baa` with upstream `5253e0d9898f222c5e3c325b6aac359e084ce7d5`, the mainline parent of the merge on the PR branch. The exact head was a draft and both required CI jobs passed. Earlier tests covered the scan predicate and a disconnected-controller benchmark. This replay uses attached controllers and the production SDL enumeration, update, snapshot, packet and rumble paths. [PR and validation request](https://github.com/larpcity/larp/pull/5349#issuecomment-7605007978) · [CI run](https://github.com/larpcity/larp/actions/runs/48497366592)

## Functional replay

The programmable SDL export backend runs six scenarios per revision. The fixtures verify an already-open controller's held button, one-tick press and axis state, detach while held, first free slot assignment with a fifth controller waiting, reconnection and rumble lifecycle. They also inject one failed enumeration. An existing connected controller still updates its state. A new controller becomes visible at tick 9 on base and tick 16 on head when the tick 8 scan fails. An unplugged open controller triggers a retry at the next tick after a failed scan. [Programmable base output](evidence/programmable-base.log) · [Programmable head output](evidence/programmable-head.log) · [SDL enumeration contract](https://wiki.libsdl.org/SDL3/SDL_GetGamepads)

Two additional scenarios per revision use SDL 3.4.2's actual virtual joystick backend on Linux. Both revisions sample a one-tick press and release on an already-open pad and deliver the virtual rumble callbacks with motor speeds 1234/5678 and 0/0. A held pad disappears on the first tick after detach, while the other slot stays held. The replacement occupies the vacant slot at logical tick 5 on base and tick 12 on head. Initial attachment after tick zero becomes visible at tick 1 on base and tick 8 on head. A scripted press during ticks 2–6 is observed by base and finishes before head opens the new device. That difference is confined to initial discovery in this scenario. [Virtual SDL base output](evidence/virtual-base.log) · [Virtual SDL head output](evidence/virtual-head.log) · [SDL virtual joystick API](https://wiki.libsdl.org/SDL3/SDL_AttachVirtualJoystick)

The fixture binds the SDL exports through the production `Api::bind` and invokes production `Thread::tick` and `Sdl::pad`. The actual virtual backend also uses the production SDL initialization and event-disable calls. The test substitutes a Linux loader, an isolated Win32 message-pump adapter and a programmable monotonic clock. The Rust fixture checks that the production tick, enumeration, snapshot and rumble method bodies match the pinned sources. The DLL loader, Windows message loop and physical USB or Bluetooth paths are outside this capture.

## Thread CPU time with connected virtual controllers

Each measurement uses a fresh isolated process pinned to CPU 31 of an AMD Ryzen 9 9955HX. The executable is built with `rustc 1.100.1 -O`. Each process warms up for 8,192 ticks, then takes `CLOCK_THREAD_CPUTIME_ID` readings bracketing 65,536 ticks with one or four connected controllers. A synthetic monotonic clock advances by 1 ms per tick. The measured loop runs without sleeping and uses the ordinary SDL function pointers with the programmable clock, a no-op message pump and no call counters. Initial and final snapshots check the expected slots and held buttons. Each size has 12 pairs, six AB and six BA, with alternating order. Startup, device creation and output verification happen outside the bracket.

| Virtual controllers | Base median, ns/tick | Head median, ns/tick | Median paired change | Paired IQR |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 1,765.310 | 1,705.023 | −3.199% | −3.996% to −2.858% |
| 4 | 6,626.936 | 6,512.406 | −1.829% | −1.967% to −1.626% |

After the measured batch, 2,048 untimed ticks use counters wrapped around real SDL calls, with eight changes per toggled controller. Both sizes go from 2,048 to 256 enumerations. The update counts stay at 2,048 on both revisions. With one controller, both revisions read 30,720 buttons and 12,288 axes and record eight expected transitions. With four controllers, both revisions read 122,880 buttons and 49,152 axes and record 16 expected transitions. The checks also verify that the controlled buttons and occupied slots match. [Raw observations with counters](evidence/cpu-samples.tsv) · [Paired statistics](evidence/cpu-summary.tsv)

These timings cover the selected Linux SDL virtual backend with a synthetic clock. Real Windows timer and message-loop cost, physical controller transport, physical motor response and in-game frame times require their own measurements.

## Reproduce

`bash verify.sh` checks all packaged files, functional logs and timing aggregates. `bash fetch-sources.sh` retrieves the exact public source files and checks their hashes. The programmable tests need Python 3 and a Rust toolchain supporting edition 2024. The isolated virtual and timing tests also need Linux with bubblewrap and user namespaces, a C compiler, the SDL 3.4.2 runtime and headers, and `taskset` for the timing run. `SDL_TEST_HEADERS` points to the directory containing `SDL3/SDL.h`. The sandbox has a private minimal `/dev`, empty `/run`, no display variables and an isolated network and process namespace. SDL starts with an empty gamepad list in every process, then the fixture attaches only its own virtual devices.

```sh
bash verify.sh
bash fetch-sources.sh
bash run.sh programmable
export SDL_TEST_HEADERS="$SDL_HEADER_ROOT"
bash run.sh virtual
bash run.sh timing
python3 benchmark.py summarize cpu-samples.tsv
```

`SDL_TEST_RUSTC`, `SDL_TEST_RUST_TOOLCHAIN` and `SDL_TEST_CC` select the build tools when needed. The timing runner defaults to the highest available logical CPU. After building, `python3 benchmark.py capture --cpu 31` selects the CPU used for the archived measurements when it is available.
