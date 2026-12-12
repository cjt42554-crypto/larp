#!/usr/bin/env python3
"""Compare the native DualSense serializer with SDL's actual HIDAPI effect builder."""

from hashlib import sha256
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import zlib


ROOT = Path(__file__).resolve().parent
VALUES = (0, 1, 255, 256, 512, 8192, 16384, 32768, 49152, 65280, 65535)
FILE_HASHES = {
    "main-gameinput.rs": "13a8b4f6d0f78a2bb59074b55121b66a6d0030b77604420916e1d2b68917eb20",
    "main-playstation.rs": "ffa4e4cd5d691c98cd9d7e5be457cb26347df2af3ee246a631dd0fd5f43b05b3",
    "release-gameinput.rs": "9b2006c5db0c77b558844ef2cb539512c40d3ce4d6b632440340bb833b002d49",
    "release-playstation.rs": "76ee3dc684ec08732e2ab41f93e9a9274867cd44245f00b8b3b8ed8d088ece6a",
    "sdl-hidapi-ps5.c": "c535231bf9ec785e4e7dc1805c5d989d534ca5b9a3f47b1fe354b224faf22a16",
}


def checked_source(name):
    data = (ROOT / name).read_bytes()
    assert sha256(data).hexdigest() == FILE_HASHES[name], name
    return data.decode("utf-8")


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


def native_code(role):
    source = checked_source(f"{role}-playstation.rs")
    gameinput = checked_source(f"{role}-gameinput.rs")
    sony = section(source, "#[derive(Clone, Copy, Debug, PartialEq, Eq)]\npub(super) enum Sony", "\nimpl Sony")
    triggers = section(source, "pub(super) type Trigger", "\n/// Real adaptive-trigger")
    crc = section(source, "fn crc32(", "\n/// The output report")
    report = section(source, "pub(super) fn rumble_report_with_lightbar(", "\n/// Builds the shutdown output report")
    speed_and_queued = section(gameinput, "    let speed = |level:", "    device.hub().rumble")
    assert "let wanted = RUMBLE_SET | u64::from(speed(low)) << 16 | u64::from(speed(high));" in speed_and_queued
    return sony, triggers, crc, report, speed_and_queued


def native_capture(work, code):
    main = """
fn main() {
    let values = __VALUES__;
    for bluetooth in [false, true] {
        for (low, high) in values.into_iter().zip(values.into_iter().rev()) {
            dump(bluetooth, low, high);
        }
        dump(bluetooth, 0, 0);
        dump(bluetooth, 0, 255);
        dump(bluetooth, 0, 256);
    }
    for level in 0..=u16::MAX {
        let other = u16::MAX - level;
        let r = rumble_report_with_lightbar(Sony::DualSense, false, 63, level, other, Triggers::default(), None);
        assert_eq!([r[1], r[3], r[4], r[39]], [0x03, (other >> 8) as u8, (level >> 8) as u8, 0]);
    }
}

fn dump(bt: bool, low: u16, high: u16) {
    let r = rumble_report_with_lightbar(Sony::DualSense, bt, if bt { 547 } else { 63 }, low, high, Triggers::default(), None);
    let bytes: String = r.iter().map(|x| format!("{x:02x}")).collect();
    println!("{} {low} {high} {bytes}", u8::from(bt));
}
"""
    path = work / "probe.rs"
    path.write_text("\n".join(x.replace("pub(super)", "pub") for x in code[:-1]) +
                    main.replace("__VALUES__", str(list(VALUES))))
    exe = work / "probe-native"
    subprocess.run([os.environ.get("RUSTC", "rustc"), "--edition", "2024", "-O", str(path), "-o", str(exe)], check=True)
    lines = subprocess.check_output([str(exe)], text=True).splitlines()
    return {tuple(map(int, row.split()[:3])): bytes.fromhex(row.split()[3]) for row in lines}


def sdl_capture(work):
    sdl = checked_source("sdl-hidapi-ps5.c")
    typedefs = section(sdl, "typedef struct\n{\n    Uint8 ucEnableBits1;", "} EDS5LEDResetState;") + "} EDS5LEDResetState;"
    effects = section(sdl, "static bool HIDAPI_DriverPS5_UpdateEffects(", "static void HIDAPI_DriverPS5_CheckPendingLEDReset(")
    rumble = section(sdl, "static bool HIDAPI_DriverPS5_RumbleJoystick(", "static bool HIDAPI_DriverPS5_RumbleJoystickTriggers(")
    wrapper = """
typedef struct SDL_HIDAPI_Device SDL_HIDAPI_Device;
typedef struct {
    SDL_HIDAPI_Device *device;
    bool enhanced_reports, vibration_supported, enhanced_rumble;
    bool lightbar_supported, playerled_supported, color_set, player_lights;
    EDS5LEDResetState led_reset_state;
    Uint8 rumble_left, rumble_right, led_red, led_green, led_blue;
    int player_index;
} SDL_DriverPS5_Context;
struct SDL_HIDAPI_Device { SDL_DriverPS5_Context *context; bool is_bluetooth; };
typedef struct SDL_Joystick SDL_Joystick;
static bool SDL_Unsupported(void) { abort(); }
static void SetLedsForPlayerIndex(DS5EffectsState_t *unused, int index) { abort(); }
static void SetLightsForPlayerIndex(DS5EffectsState_t *unused, int index) { abort(); }
static DS5EffectsState_t payload;
static bool HIDAPI_DriverPS5_InternalSendJoystickEffect(
        SDL_DriverPS5_Context *ctx, const void *effect, int size, bool app) {
    assert(size == sizeof(payload));
    memcpy(&payload, effect, sizeof(payload));
    return true;
}
static_assert(sizeof(DS5EffectsState_t) == 47);
static_assert(offsetof(DS5EffectsState_t, ucEnableBits3) == 38);
"""
    main = r"""
static void dump(int enhanced, Uint16 low, Uint16 high) {
    SDL_DriverPS5_Context ctx = {.vibration_supported=true, .enhanced_rumble=enhanced != 0};
    SDL_HIDAPI_Device dev = {.context=&ctx};
    ctx.device = &dev;
    assert(HIDAPI_DriverPS5_RumbleJoystick(&dev, NULL, low, high));
    printf("%d %u %u %02x %02x %02x %02x\n", enhanced, low, high,
           payload.ucEnableBits1, payload.ucEnableBits3, payload.ucRumbleRight, payload.ucRumbleLeft);
}
int main(void) {
    const Uint16 values[] = {__VALUES__};
    const size_t count = sizeof(values) / sizeof(values[0]);
    for (int enhanced = 0; enhanced <= 1; ++enhanced) {
        for (size_t i = 0; i < count; ++i) dump(enhanced, values[i], values[count - 1 - i]);
        dump(enhanced, 0, 0);
        dump(enhanced, 0, 255);
        dump(enhanced, 0, 256);
    }
}
"""
    preamble = """#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t Uint8;
typedef uint16_t Uint16;
#define SDL_zero(x) memset(&(x), 0, sizeof(x))
"""
    path = work / "probe.c"
    # Keep the SDL copyright and license from the original translation unit.
    license_text = sdl[:sdl.index("#include")]
    path.write_text(license_text + preamble + typedefs + wrapper + effects + rumble +
                    main.replace("__VALUES__", ", ".join(str(x) for x in VALUES)))
    exe = work / "probe-sdl"
    subprocess.run([os.environ.get("CC", "cc"), "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", str(path), "-o", str(exe)], check=True)
    lines = subprocess.check_output([str(exe)], text=True).splitlines()
    return {tuple(map(int, row.split()[:3])): bytes.fromhex("".join(row.split()[3:])) for row in lines}


def main():
    native = native_code("main")
    assert native == native_code("release"), "rumble serializer or input conversion differs from the reported release"
    digest = sha256("\n".join(native).encode("utf-8")).hexdigest()
    with TemporaryDirectory(dir=ROOT) as temp:
        reports = native_capture(Path(temp), native)
        sdl = sdl_capture(Path(temp))

    print(f"Native serializer and level conversion match release and main, SHA256 {digest}")
    print("Verified all 65,536 16-bit levels on each native USB motor in an opposite-direction sweep")
    print("low,high,native_flag0,native_flag2,native_right,native_left,sdl_legacy_flag0,"
          "sdl_legacy_flag2,sdl_legacy_right,sdl_legacy_left,sdl_enhanced_flag0,sdl_enhanced_flag2,"
          "sdl_enhanced_right,sdl_enhanced_left")
    for (bt, low, high), r in reports.items():
        if bt:
            usb = reports[(0, low, high)]
            assert len(r) == 547 and r[:3] == b"\x31\x00\x10"
            assert r[3:50] == usb[1:48]
            assert int.from_bytes(r[74:78], "little") == zlib.crc32(b"\xa2" + r[:74])
            assert not any(r[78:])
            continue
        assert len(r) == 63 and r[0] == 0x02
        native_fields = bytes([r[1], r[39], r[3], r[4]])
        legacy, enhanced = sdl[(0, low, high)], sdl[(1, low, high)]
        right, left = high >> 8, low >> 8
        assert native_fields == bytes([3, 0, right, left])
        assert legacy == bytes([3 if right or left else 0, 0, right >> 1, left >> 1])
        assert enhanced == bytes([2 if right or left else 0, 4 if right or left else 0, right, left])
        print(f"{low},{high}," + ",".join(f"0x{x:02x}" for x in native_fields + legacy + enhanced))


if __name__ == "__main__":
    main()
