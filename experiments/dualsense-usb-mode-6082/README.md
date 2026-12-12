# Comparing native wired DualSense vibration with SDL 3.4.22 on #6082

The [reporter's native trace](https://github.com/larpcity/larp/issues/6082#issuecomment-7648078778) contains intermediate motor bytes with the legacy vibration flags. The [new diagnostic commit](https://github.com/cjt42554-crypto/larp/commit/b602ce445e03aadd163f7d0ce35fe9851d1523e0) changes just the vibration mode of active USB packets on eligible controllers. Adaptive triggers stay on the native path. Whether this changes the physical response is open.

## One optional hardware check

Use the same separate source checkout and Windows build procedure as the [first probe](https://github.com/cjt42554-crypto/larp/commit/113593974bad4f6cc5f17cbbbe51d9b1f42bfb99). The new commit is one step on top of that probe. For a clean checkout of the experiment without touching your normal install, run these commands from a separate parent directory.

```powershell
git clone --single-branch --branch test/dualsense-usb-mode-6082 https://github.com/cjt42554-crypto/larp.git larp-usb-trial
cd larp-usb-trial
git rev-parse HEAD
cargo build --locked --release -p larp --features diagnostics
$env:LARP_LOG = 'info'
```

Check that HEAD starts with `b602ce44`. Launch that build from the same shell with the same native USB setup and working adaptive triggers as before. Keep SDL off and leave other settings alone. Try one familiar effect. Search the log for `DualSense USB rumble comparison`. Only the two booleans and your impressions matter. No logs or tables are needed.

- `enhanced=true` means the trial selected the new mode. A false value leaves the original mode in place.
- `completed=true` means the existing Windows write helper returned success on the first nonzero motor report. It cannot measure physical delivery or the response of the motors. The line appears once per connection, if there is a nonzero report.
- Going back to the previous executable removes the trial. The firmware query is read-only. No firmware update or new saved setting is involved.

## What changed

The build with `diagnostics` reads feature report `0x20` on a wired DualSense with output capacity at least 48 and feature capacity at least 46 bytes. It requires a successful reply with the right ID and a little-endian version at bytes 44 and 45 from `0x0224` through `0xfffe`. The Windows feature helper supplies the buffer capacity and success flag. It does not expose the actual number of bytes filled. The trial takes a conservative approach to missing firmware data. [SDL's gate](https://github.com/libsdl-org/SDL/blob/4efb4a0d95e8187a77f2574d197e6843e483c5bf/src/joystick/hidapi/SDL_hidapi_ps5.c#L434-L447) also permits an Edge or a zero version.

| Active USB effect | Vibration bits at byte 1 / 39 | Left and right motor values |
| --- | --- | --- |
| Existing native | `03 / 00` | high byte of each request |
| [SDL legacy](https://github.com/libsdl-org/SDL/blob/4efb4a0d95e8187a77f2574d197e6843e483c5bf/src/joystick/hidapi/SDL_hidapi_ps5.c#L721-L744) | `03 / 00` | high byte shifted right once more |
| SDL improved and eligible native trial | `02 / 04` | high byte of each request |

The [patch](usb-mode.patch) preserves trigger enables and payloads, LED setup, ordinary stops, the disconnect report, Bluetooth, DualShock 4, and the shared curve. SDL has different start and stop logic. SDL's choice of driver and firmware branch in the actual run is unknown. [Routing review](routing.md) covers the separate USB audio path and the native trigger writer. Write cadence and audio mixing remain possible factors.

## Reproduce the software checks

Use a local Git repository containing the first probe commit and a clean copy of the pinned SDL C file, Git, Python 3, a C17 compiler and Rust with edition 2024. The replay extracts the actual functions into temporary files and replaces SDL's transport with a memory sink. It never opens a controller. The optional source comparison needs both upstream commits in [routing.txt](routing.txt).

```bash
curl -fsSL https://raw.githubusercontent.com/libsdl-org/SDL/4efb4a0d95e8187a77f2574d197e6843e483c5bf/src/joystick/hidapi/SDL_hidapi_ps5.c -o SDL_hidapi_ps5.c
python3 -B sweep.py /path/to/larp SDL_hidapi_ps5.c
python3 -B verify-sources.py /path/to/larp
```

[Replay](sweep.py) and [Rust checks](sweep.rs) verify both input source hashes and the exact patched Rust file. The sweep covers 65,536 firmware words and three ordered series of motor requests for each value of `v` from 0 through 65,535. These are `(v,0)`, `(0,v)` and `(v,65535-v)`. They cover every single-motor level, with repeats, and one diagonal of the two-motor space. Each request exercises 48, 63 and 64 byte reports with both light bar and two-trigger effects independently on and off.

- [Results](sweep.txt) cover 2,359,296 native reports. Only the two intended bits changed on active reports. All 196,096 nonzero requests matched the four final SDL improved motor fields. All 512 quantized stops kept the native flags, which SDL clears. A start packet can precede SDL's final effect, so this comparison only uses the final payload.
- [HLE test results](tests.tsv) use Rust 1.100.1 targeting Windows GNU under Wine and Xvfb. The first tree is the new diagnostic commit. The second is its clean trial merge with upstream `044035b93681abdf5b73c64a659f66aace24fdc3`. Rebuild with `cargo test --locked -p larp-hle --lib --target x86_64-pc-windows-gnu --no-run` with and without `--features diagnostics`, then run each test executable with `--test-threads=1`. No controller, physical USB trace, title or native Windows measurement was used.

Cache: NONE. AI-assisted.
