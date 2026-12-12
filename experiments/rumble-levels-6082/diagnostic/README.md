# Temporary DualSense rumble diagnostics

Build the [diagnostic commit](https://github.com/cjt42554-crypto/larp/commit/113593974bad4f6cc5f17cbbbe51d9b1f42bfb99) in a separate checkout, or apply [rumble-probe.patch](rumble-probe.patch) to main at `e59310e272f0701ca7c26a5eef8dfa144844bf9e`. The existing `diagnostics` build feature compiles the probe and its dedicated trace target. Use the existing trace filter `LARP_LOG=info,larp_hle::rumble_probe=trace` when launching that build. The standard release and diagnostics defaults produce no samples. [Reported behavior and comparison request](https://github.com/larpcity/larp/issues/6082#issuecomment-7641349912)

For a direct comparison, use one controller and repeat the same short vibration sequence once with native HID and once with SDL. In the SDL run, the trace shows the levels handed to SDL, and the separate [HIDAPI effect replay](../README.md) shows its legacy and enhanced report fields. The probe itself need not open another hardware handle or change the game's settings.

| Channel | Field values recorded |
| --- | --- |
| `queue` | The two 16-bit levels immediately after GameInput stores them in the rumble queue |
| `native_usb` and `native_bluetooth` | The 16-bit request, left and right motor bytes, and only the vibration bits of flag0 and flag2 from the report about to be written |
| `sdl` | The two 16-bit levels immediately before the SDL call |

Each channel records at most 16 changes over the process lifetime. It skips the leading zero and folds consecutive identical values. A change back to zero after a nonzero value remains visible while the buffer has space. The native flag2 field is absent when the report does not contain it. Samples carry no slot, device identity, handle, path, raw packet, trigger effects or light bar values. Log lines are written by the existing rumble worker after the sample lock is released. When an input or device thread cannot take the sample lock immediately, it skips that observation. Consequently the logs give representative values, and the program may coalesce several queued writes into one device call. Run with one controller to avoid interleaving different devices on the same channel.

The [test fixture](fixture/template.rs) extracts the patched GameInput entry point, rumble worker, SDL send function and native HID report builder with their probe call sites. The fixture replaces the device calls with synthetic inputs and a fake SDL callback. It exercises simultaneous left and right levels, a duplicate request, clamping, collection of the stop transition, and verification of the motor fields on both HID transports. A tracing subscriber verifies the emitted fields directly. Three additional tests check the cap, deduplication, and removal of non-vibration bits from native packets.

## Using the probe

Build from the root of that diagnostic checkout with the usual Windows build prerequisites.

```powershell
cargo build --locked --release -p larp --features diagnostics
$env:LARP_LOG = 'info,larp_hle::rumble_probe=trace'
```

Launch that build normally from the same shell. Keep the two captures separate. Run the following command from this diagnostic folder, replacing the path with one plain-text log. The reader recognizes the standard tracing text output, including colored output. It reads locally and only prints sample numbers, a fixed channel name and validated decimal fields. A dash marks a field that was absent. It exits with a nonzero status if it found no records.

```powershell
python extract.py path/to/play.log > native.tsv
```

Check the short table before sharing it. [Example output](synthetic.tsv) comes from a synthetic replay of both HID transports and the SDL boundary together. Real hardware normally exercises only one of these paths per run. Each channel counts its own changes. Compare the range and the first intermediate values within a channel, as queue and wire record numbers need not align. A native packet sample describes an attempted write. It says nothing about USB delivery or strength felt at the controller.

## Verifying the fixture

From this folder run `bash verify.sh /path/to/larp` on a host with Git, Bash, Python 3, sha256sum, Cargo and the pinned base commit in the local LARP repository. The script extracts the three source files from Git into a temporary folder, applies the patch, checks all four resulting file hashes against the diagnostic commit and builds the selected tracing dependencies. It checks the sample fields and the formatted output with and without tracing. It needs no title or controller and leaves the checkout untouched.

Windows GNU `cargo check --locked -p larp-hle --target x86_64-pc-windows-gnu` passed with Rust 1.100.1 both with and without `--features diagnostics`. The diagnostics HLE test binary reported 581 passed, 9 ignored and 0 failed under Wine/Xvfb. Physical DualSense output and the reporter's real input sequence are unverified.
