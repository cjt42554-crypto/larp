#!/usr/bin/env python3
"""Compare a diagnostics-only native USB candidate with both SDL 3.4.22 output modes."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
BASE = "113593974bad4f6cc5f17cbbbe51d9b1f42bfb99"
FILE = "crates/larp-hle/src/modules/gameinput/playstation.rs"
OLD = "fafbc7b6cc6ff56691cbe78304f28c8877cac7545a1448406d2d3a4b246da9ff"
NEW = "85157994a2a4d1db87251fc2df3c75d53dac2a39e366afe9a1af8c327fdef729"
SDL = "c535231bf9ec785e4e7dc1805c5d989d534ca5b9a3f47b1fe354b224faf22a16"


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


def native_capture(work, repo):
    old = subprocess.check_output(["git", "-C", repo, "show", f"{BASE}:{FILE}"])
    assert sha256(old).hexdigest() == OLD
    dst = work / FILE
    dst.parent.mkdir(parents=True)
    dst.write_bytes(old)
    subprocess.run(["git", "apply", "--whitespace=error-all", HERE / "usb-mode.patch"],
                   check=True, cwd=work)
    assert sha256(dst.read_bytes()).hexdigest() == NEW
    text = dst.read_text()
    marker = ("pub(super) fn rumble_report_with_lightbar(", "\n/// Builds the shutdown output report")
    report = section(text, *marker)
    assert report == section(old.decode(), *marker)
    code = [
        section(text, "#[derive(Clone, Copy, Debug, PartialEq, Eq)]\npub(super) enum Sony", "\nimpl Sony"),
        section(text, "pub(super) type Trigger", "\n/// Real adaptive-trigger"),
        section(text, "fn crc32(", "\n/// The output report"),
        report,
        (HERE / "sweep.rs").read_text(),
    ]
    rs = work / "fixture.rs"
    rs.write_text("\n".join(code).replace("pub(super)", "pub"))
    exe = work / "native"
    subprocess.run([os.environ.get("RUSTC", "rustc"), "--edition=2024", "-O", "--cfg",
                    'feature="diagnostics"', rs, "-o", exe], check=True)
    return subprocess.check_output([str(exe)])


def sdl_capture(work, sdl):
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
    const Uint8 fields[] = {
        payload.ucEnableBits1, payload.ucEnableBits3,
        payload.ucRumbleRight, payload.ucRumbleLeft
    };
    assert(fwrite(fields, 1, 4, stdout) == 4);
}
int main(void) {
    for (unsigned i = 0; i <= 65535; ++i) {
        for (unsigned mode = 0; mode <= 1; ++mode) {
            dump(mode, i, 0);
            dump(mode, 0, i);
            dump(mode, i, 65535 - i);
        }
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
                    main)
    exe = work / "probe-sdl"
    subprocess.run([os.environ.get("CC", "cc"), "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", str(path), "-o", str(exe)], check=True)
    return subprocess.check_output([str(exe)])




def verify(native, sdl):
    assert len(native) == 65536 * 12
    assert len(sdl) == 2 * len(native)
    active = stopped = 0
    for i in range(65536):
        for j, (low, high) in enumerate(((i, 0), (0, i), (i, 65535 - i))):
            left, right = low >> 8, high >> 8
            pos = 12 * i + 4 * j
            trial = native[pos:pos + 4]
            legacy = sdl[24*i + 4*j:24*i + 4*j + 4]
            improved = sdl[24*i + 4*j + 12:24*i + 4*j + 16]
            if left or right:
                assert legacy == bytes((3, 0, right >> 1, left >> 1))
                assert trial == improved == bytes((2, 4, right, left))
                active += 1
            else:
                assert trial == bytes((3, 0, 0, 0))
                assert legacy == improved == bytes(4)
                stopped += 1
    assert (active, stopped) == (196096, 512)
    print(f"Firmware values checked: 65536")
    print(f"Native reports checked: {12 * (active + stopped)}")
    print(f"Pairs matching the final SDL enhanced motor fields when active: {active}")
    print(f"Quantized stops keeping the existing native mode: {stopped}")
    print("Native fields SHA256", sha256(native).hexdigest())
    print("SDL fields SHA256", sha256(sdl).hexdigest())


def main():
    if not __debug__:
        raise RuntimeError("Assertions required. Disable Python optimization.")
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("sdl_ps5_c", type=Path)
    args = parser.parse_args()
    source = args.sdl_ps5_c.read_bytes()
    assert sha256(source).hexdigest() == SDL
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        verify(native_capture(work, args.repo), sdl_capture(work, source.decode()))


if __name__ == "__main__":
    main()
