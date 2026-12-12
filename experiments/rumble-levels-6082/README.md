# DualSense motor report comparison for #6082

The [optional source probe](diagnostic/README.md) captures game requests and outgoing motor fields. The [log reader](diagnostic/extract.py) prints a small numeric table so a comparison can be shared without publishing the original log.

The reporter's A/B saw the same off-or-full sensation with the PS5 curve enabled and disabled, and graded rumble with SDL 3.4.22. The pinned code used here is LARP v1.3.1 `01a5913403c7`, LARP main `e59310e272f0`, and SDL release 3.4.22 `4efb4a0d95e8`. [Reporter A/B](https://github.com/larpcity/larp/issues/6082#issuecomment-7641349912) · [LARP native report builder](https://github.com/larpcity/larp/blob/e59310e272f0701ca7c26a5eef8dfa144844bf9e/crates/larp-hle/src/modules/gameinput/playstation.rs#L960-L1051) · [SDL HIDAPI effect builder](https://github.com/libsdl-org/SDL/blob/4efb4a0d95e8187a77f2574d197e6843e483c5bf/src/joystick/hidapi/SDL_hidapi_ps5.c#L706-L783)

Both LARP backends receive the same two 16-bit fields from GameInput's `set_rumble` and the hub's rumble pump. A title hook can still change the incoming values before they reach this entry point, which matters when comparing whole runs. In the replay, the reported release and main have identical native serializer and input conversion code. [GameInput setter](https://github.com/larpcity/larp/blob/e59310e272f0701ca7c26a5eef8dfa144844bf9e/crates/larp-hle/src/modules/gameinput.rs#L1695-L1718) · [Hub rumble pump](https://github.com/larpcity/larp/blob/e59310e272f0701ca7c26a5eef8dfa144844bf9e/crates/larp-hle/src/modules/gameinput.rs#L1066-L1075)

| Input, left / right | LARP native flag0 / flag2, right / left | SDL legacy flag0 / flag2, right / left | SDL enhanced flag0 / flag2, right / left |
| --- | --- | --- | --- |
| 8,192 / 8,192 | `03 / 00, 20 / 20` | `03 / 00, 10 / 10` | `02 / 04, 20 / 20` |
| 256 / 32,768 | `03 / 00, 80 / 01` | `03 / 00, 40 / 00` | `02 / 04, 80 / 01` |
| 0 / 0 | `03 / 00, 00 / 00` | `00 / 00, 00 / 00` | `00 / 00, 00 / 00` |

The output fields are in hex and relative to the common DualSense payload. SDL may send a separate transition packet when starting rumble. The table uses the final payload for each request. The native test sweeps all 65,536 inputs on each USB motor in opposite directions and sees the high eight bits in each native output. The selected native Bluetooth cases also check the same payload, CRC and zero padding. [Full output](tested-matrix.txt)

The source-level differences apply when SDL's PS5 HIDAPI driver is selected. The replay invokes actual SDL and LARP serializer code and captures bytes before hardware I/O. Physical motor response and the incoming levels in the reporter's game session require on-device measurements. Existing `LARP_HAPTICS_LOG` tracks USB audio actuator levels, while the HID motor capture needs instrumentation at `set_rumble` and just before the native write. [Haptics log definition](https://github.com/larpcity/larp/blob/e59310e272f0701ca7c26a5eef8dfa144844bf9e/docs/environment-variables.md#L65) · [Native write](https://github.com/larpcity/larp/blob/e59310e272f0701ca7c26a5eef8dfa144844bf9e/crates/larp-hle/src/modules/gameinput/playstation.rs#L1796-L1810)

Run from a disposable copy of this folder with Python 3, a Rust 2024 toolchain, a C17 compiler and an authenticated GitHub CLI. The replay verifies all downloaded source hashes before compiling the extracted functions with stub device boundaries. It runs in a temporary directory, without opening a device.

```bash
bash fetch.sh
python3 replay.py > observed.txt
diff -u tested-matrix.txt observed.txt
```
