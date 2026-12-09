# XApu pitch and queue probe for #3794

A 1,000 Hz mono tone sampled at 24 kHz returns at **1,000 Hz** through Larp's PCM converter with pitch `0.5`, and **2,000 Hz** with pitch `1.0`, when the result is interpreted at 48 kHz. RMS differs by about **0.04 dB** in this tone comparison. A second synthetic command reports `pitch=2.0` but returns **480 unchanged 1,000 Hz samples** because 1,440 previously converted samples were already queued. These are separable measurements of frequency, gain, and queued output. [Issue #3794](https://github.com/larpcity/larp/issues/3794) · [Current converter and output queue](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/apu.rs#L479-L521)

The converter source is byte-identical on `v1.3.0` and main `26f9a8e2`. The reporter's diagnostic `af5df77e` is based on `v1.3.0` and changes only context-allocation logging. Tests here exercise mono `XApuConnect`, `XApuEnqueueCommand`, and `XApuDequeueResult` using generated finite PCM and Opus. The rates label the synthetic source and the playback interpretation of its output. A caller supplies pitch as input frames per output frame. [Reporter diagnostic build](https://github.com/Altroo/larp/commit/af5df77ee9574fa08919dda228674cb39be9b319) · [Process kinds and command fields](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/apu.rs#L36-L39) · [Pitch command layouts](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/apu.rs#L88-L111)

| Mode | Input and command | Readback at 48 kHz |
| --- | --- | --- |
| 1, Opus decode | Same valid Opus packet, initial/target pitch `1.0/1.0` versus `0.5/2.0` | 960 samples, byte-identical, reported pitch `1.0` both times |
| 2, Opus decode and convert | Opus from a 1,000 Hz, 48 kHz tone, pitch `0.5` | 4,800 samples, 499.99 Hz, RMS 0.176450 |
| 3, float PCM convert | 1,000 Hz, 24 kHz input, pitch `0.5` | 4,800 samples, 1,000 Hz, RMS 0.176022 |
| 3, float PCM convert | Same 24 kHz input, pitch `1.0` | 4,800 samples, 2,000 Hz, RMS 0.176777 |
| 3, float PCM convert | 1,000 Hz, 48 kHz input, pitch `1.0` | 4,800 samples, 1,000 Hz, RMS 0.176777 |
| 3, float PCM convert | Same 48 kHz input, pitch `1.5` | 4,800 samples, 1,500 Hz, RMS 0.176588 |
| 3, float PCM queued at unity | 1,440 unity-rate samples pending, process command sets target `2.0` | 480 samples at 1,000 Hz, RMS 0.176777, reported pitch `2.0` |

All four test functions passed on an x86-64 Windows GNU binary under GE-Proton11-16 in a separate Wine prefix. Each case checks finite PCM, bounds its buffers and verifies completion through the command API. The full imported XApu module also passed 13 tests, including its ABI layout test. The measured frequency and RMS come from the returned f32 samples. Eight FNV-1a PCM signatures match between unmodified source, the probe with the switch unset, and the probe enabled. [Unmodified results](results/baseline.log) · [Probe disabled](results/disabled.log) · [Probe enabled](results/enabled.log) · [Module tests](results/module-tests.log)

## Scope and diagnostic boundary

The reporter confirmed allocation of 350 SHAPE XMA slots. The first observed decoded packet is process `1`, which creates a 48 kHz Opus decoder without the Larp converter. The existing `first packet decoded` sentinel is process-wide and can also fire for a successful PCM conversion. In the FIFO-first synthetic run it fires for process `3`, then processes `1` and `2` execute without another sentinel. One such INFO line gives the first process type with output. The title's engine and door voice remain unidentified. [One-time result reporting](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/apu.rs#L351-L364) The converter sees title-supplied pitch and ramp scalars, so the diagnostic can establish use of converters `2` or `3` and record what they were asked to do. Correlating one of those streams with the reported sound requires observing the title's voice boundary. The reported pitch reflects conversion of new input, while the output buffer drains the older queued frames first. [Reporter diagnostic](https://github.com/larpcity/larp/issues/3794#issuecomment-7551799929) · [Upstream source trace](https://github.com/larpcity/larp/issues/3794#issuecomment-7552142541) · [Converter selection](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/apu.rs#L394-L404)

The setup wrapper hands the original arguments to the title's own initializer. The reported endpoint success can be compared to the actual stream's `WAVEFORMATEX` and static/dynamic object allocation. For a dynamic `ISpatialAudioObject`, Windows takes position in listener-relative metres and volume as a separate amplitude. A test on an existing Windows endpoint can submit one fixed 1,000 Hz mono buffer at fixed gain and compare static bed, a dynamic object at 0.5 m, and the same object at 50 m, each with held position. Record format, available object count, the `HRESULT` values, and frequency and RMS per interval. Check buffer size against frame count times `nBlockAlign`. This is an independent Windows renderer control for distance, gain, sample-clock and missing-object hypotheses. It requires an already available dynamic-object render path. The source of the title's own distance or possible Doppler inputs is outside this synthetic fixture. [Larp initializer path](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/spatial_fallback.rs#L173-L205) · [Windows object positions](https://learn.microsoft.com/en-us/windows/win32/api/spatialaudioclient/nf-spatialaudioclient-ispatialaudioobject-setposition) · [Windows dynamic audio objects](https://learn.microsoft.com/en-us/windows/win32/coreaudio/render-spatial-sound-using-spatial-audio-objects) · [Windows buffer contract](https://learn.microsoft.com/en-us/windows/win32/api/spatialaudioclient/nf-spatialaudioclient-ispatialaudioobjectbase-getbuffer)

The open spatial PRs relevant to this boundary cover initializer success and failure logging, title shutdown, and a distinct speaker-bed setup. XApu scheduling and the unity-pitch optimization touch the same converter source. This temporary diagnostic is a separate patch to that source and applies beside the context-allocation change. [Success logs #3827](https://github.com/larpcity/larp/pull/3827) · [Failure logs #4486](https://github.com/larpcity/larp/pull/4486) · [Shutdown logs #4447](https://github.com/larpcity/larp/pull/4447) · [Spatial bed #2997](https://github.com/larpcity/larp/pull/2997) · [XApu scheduling #3858](https://github.com/larpcity/larp/pull/3858) · [Unity pitch #2903](https://github.com/larpcity/larp/pull/2903)

## Temporary probe and replay

The patch enables numeric INFO records from `XApuConnect` and successful converter commands when `LARP_XAPU_PITCH_PROBE=1` is set at launch. It caps output over the lifetime of the process to one connection and eight commands for each of process types `2` and `3`. The fields include the requested and reported pitch, ramp, input byte count, queue frames before and after, and output frame/byte counts. This is a temporary build-only switch for a focused investigation. Drop the patch after that run. The stock filter can retain its default level.

Use a clone containing `26f9a8e2b399cefb8937544d9692dfecd45c3feb`. The prepare script checks the pinned `apu.rs` SHA-256 and imports the actual HLE into a standalone Rust test crate. Only export registration and HRESULT definitions are stand-ins. The cargo lock retains the versions used by the original repo. The PowerShell script prepares baselines, builds for native Windows MSVC, runs both switch states, and checks identical PCM signatures and the trace caps.

```powershell
pwsh -File run-native.ps1 -Checkout "C:\work\larp" -Results "C:\work\xapu-check"
```

The tests can also be built for `x86_64-pc-windows-gnu` with a working MinGW linker and run through Wine. For the archived records, use the CPU-only audit.

```sh
sha256sum -c SHA256SUMS
python3 -B verify.py results
```
