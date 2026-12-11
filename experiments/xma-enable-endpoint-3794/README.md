# Audio command and endpoint checks for #3794

Two v1.3.0 captures recorded ACP command `2` (register messages), with zero first occurrences of commands `5` and `6` (enable one XMA context or a set of contexts). The older attachment had two spatial initializer failures during play. The new attachment recorded 23 successful default-endpoint setups, all with `force_stereo=Some(0)`. Its only no-output message came 35.402 ms after window-close suspension began. The new attachment is a separate capture from the excerpts in that comment, so the counts and timing refer to the attachment. The shutdown warning is handled on main by #4447. [Older capture](https://github.com/larpcity/larp/issues/3794#issuecomment-7547496945) · [New capture](https://github.com/larpcity/larp/issues/3794#issuecomment-7590068825) · [Shutdown handling](https://github.com/larpcity/larp/pull/4447)

`Acp::submit` emits the command marker before handling the request. Decode or ring failures therefore cannot account for missing enable markers at this boundary when INFO is captured. The recorded process-1 packet confirms one Opus decode. XApu reports only the first decoded packet across all process kinds. The separate XApu probe logs a successful converter connection before processing any mode-2 or mode-3 commands. The original reporter ran that probe, and the new attachment came from stock v1.3.0. [Command IDs](https://github.com/larpcity/larp/blob/f2d29fea48a920b608c2e750d25ebfe06e0288c2/crates/larp-hle/src/modules/audio.rs#L569-L573) · [Command marker](https://github.com/larpcity/larp/blob/f2d29fea48a920b608c2e750d25ebfe06e0288c2/crates/larp-hle/src/modules/audio.rs#L1475-L1509) · [First decoded packet](https://github.com/larpcity/larp/blob/f2d29fea48a920b608c2e750d25ebfe06e0288c2/crates/larp-hle/src/modules/apu.rs#L351-L364) · [Original probe observation](https://github.com/larpcity/larp/issues/3794#issuecomment-7554222488)

## Endpoint-free command control

The existing native audio suite passed 24 tests at release `f2d29fea48a920b608c2e750d25ebfe06e0288c2` and 27 at main `e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad`. The replay adds two controls beside the same ring test in a scratch copy. Registering notifications twice leaves all 1,024 of the test ring's sentinel bytes intact and logs one command `2`. Enabling the valid synthetic context through command `5` or batch command `6` logs the matching first enable and writes all 1,024 bytes of the ring. Both controls pass on both revisions without Windows audio or an endpoint. The fixture keeps the existing test's sample-count, refill and wraparound assertions. [Upstream ring test](https://github.com/larpcity/larp/blob/f2d29fea48a920b608c2e750d25ebfe06e0288c2/crates/larp-hle/src/modules/audio.rs#L2114-L2212)

```sh
# Run on a disposable checkout of one of the pinned revisions.
python3 /path/to/replay-acp-control.py "$larp_checkout"
cargo test --locked --manifest-path "$larp_checkout/tools/audio-tests/Cargo.toml" \
  --lib audio::tests::acp_log_single_xma_control -- --exact --nocapture
cargo test --locked --manifest-path "$larp_checkout/tools/audio-tests/Cargo.toml" \
  --lib audio::tests::acp_log_batch_xma_control -- --exact --nocapture
```

Run the controls in separate processes because Larp deduplicates command markers within one process. Run `python3 inspect-play-log.py path/to/play.log` to recount either linked issue attachment. The script strips ANSI terminal markup and returns counts, timing offsets and a file digest without copying raw log contents.

## Stereo and surround comparison

The suggested A/B measures what the title sends, since the existing command handler enables a valid XMA context independently of a Windows endpoint. If a tester already has an endpoint with real stereo and multichannel modes, keep the Larp build, profile, audio backend and save fixed. Capture the actual default output configuration before each run and compare the same audible cues plus ACP command `5`/`6` markers. A same-device stereo and multichannel mode pair controls more variables than switching between two drivers. Speaker mix channels and spatial-object capability are distinct observations. The static speaker mask describes available speaker positions, and the dynamic object count is a system capability. The location of an individual mixer voice remains unobserved. [Shared mix format](https://learn.microsoft.com/en-us/windows/win32/api/audioclient/nf-audioclient-iaudioclient-getmixformat) · [Static object support](https://learn.microsoft.com/en-us/windows/win32/api/spatialaudioclient/nf-spatialaudioclient-ispatialaudioclient-getnativestaticobjecttypemask) · [Dynamic object limit](https://learn.microsoft.com/en-us/windows/win32/api/spatialaudioclient/nf-spatialaudioclient-ispatialaudioclient-getmaxdynamicobjectcount)

`endpoint-capabilities.cpp` queries the two standard default playback roles. It prints the shared mix channel count, sample rate, bit container and, when available, speaker mask. It separately queries spatial static and dynamic capability with independent HRESULTs. The helper only queries default endpoint capabilities. Build using the Windows SDK and an x64 Visual Studio Developer Command Prompt, or a recent MinGW-w64 toolchain.

```bat
cl /nologo /std:c++17 /EHsc /W4 /O2 endpoint-capabilities.cpp /link ole32.lib uuid.lib
endpoint-capabilities.exe
```

```sh
x86_64-w64-mingw32-g++ -std=c++17 -Wall -Wextra -Werror -O2 -static \
  endpoint-capabilities.cpp -o endpoint-capabilities.exe -lole32 -luuid
```

The MinGW PE32+ program was exercised in GE-Proton11-16 Wine. Both roles returned a two-channel 48 kHz mix, `0x00000003` speaker mask, a dynamic object limit of zero, and `E_NOTIMPL` for the static object query. Native Windows still needs an actual stereo/surround A/B on hardware. The analysis bundle contains source files and aggregate counts from the linked captures.
