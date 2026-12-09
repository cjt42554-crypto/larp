#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build selected unmodified Larp Rust mapping routines as a CPU test executable."""

import argparse
import os
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
HLE = "crates/larp-hle/src"
INPUT = f"{HLE}/modules/gameinput"
MAIN = "be926498685e2067f992b5f5db2f07d06fc45ed2"
REVISIONS = {
    "release": "f2d29fea48a920b608c2e750d25ebfe06e0288c2",
    "main": MAIN,
    "latest": "fa29b64edab86746ee7b1dbbb99984b42e517077",
    "pr3247": "7edf846f2291a84acc5f3d3d822100bafa242160",
    "pr3173": "0bb6fe609632ad462d5a6eadb4ea2e1eabbf1cf5",
}
FUNCTIONS = ("parse_vk", "parse_ini_text", "key_held", "walk_keys", "key_list", "build_bindings",
             "preset_entries", "bound_vk_held", "any_bound_vk_held", "is_mouse_vk",
             "eval_buttons", "apply_driving_overrides")
TESTS = (
    "classic_ctrl_sends_b_while_driving_and_in_cinematic_vehicle_menus",
    "modern_ctrl_still_suppresses_horn_while_leaning",
    "eval_buttons_yields_vehicle_overrides_while_radial_wheel_is_open",
    "driving_active_yields_when_menu_or_shop_is_open",
    "apply_driving_overrides_preserves_triggers_and_lean_while_radial_wheel_is_open",
    "radio_latch_keeps_radio_wheel_open_and_yields_to_lb_radial_wheel",
)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True)


def match(src, pattern):
    found = re.search(pattern, src, re.M | re.S)
    if not found:
        raise ValueError(f"source item missing: {pattern}")
    return found.group()


def func(src, name, indent=""):
    return match(src, rf"^{indent}(?:pub(?:\([^\n]+?\))? )?fn {name}\(.*?^{indent}\}}")


def decl(src, prefix, end=r"\}"):
    return match(src, rf"^(?:(?:#\[[^\n]+\])\n)*{prefix}.*?^{end}")


def from_ref(repo, revision, override):
    mouse = override.read_text() if override else git(repo, "show", f"{revision}:{INPUT}/mouse.rs")
    input_rs = git(repo, "show", f"{revision}:{INPUT}.rs")
    hud_rs = git(repo, "show", f"{revision}:{HLE}/mousehook.rs")
    vehicle_rs = git(repo, "show", f"{revision}:{HLE}/vehicle.rs")
    return mouse, input_rs, hud_rs, vehicle_rs


def generate(mouse, input_rs, hud_rs, vehicle_rs):
    sources = ["#![allow(dead_code, unused_imports)]\nuse std::{collections::HashMap, time::Instant};"]
    opts = []
    sources += [decl(input_rs, r"struct KeyState \{")]
    sources += [match(input_rs, rf"^const {name}: u32 = [^\n]+")
                for name in ("MENU", "VIEW", "A", "B", "X", "Y", "LEFT_STICK", "RIGHT_STICK",
                             "LEFT_SHOULDER", "RIGHT_SHOULDER", "UP", "DOWN", "LEFT", "RIGHT")]
    sources += [decl(mouse, rf"struct {name} \{{") for name in ("Bindings", "FlightBinds")]
    sources += [decl(mouse, r"impl FlightBinds \{")]
    sources += [match(mouse, rf"^const MB_{name}: u32 = [^\n]+")
                for name in ("LEFT", "RIGHT", "MIDDLE", "X1", "X2")]
    sources += [decl(mouse, r"pub\(crate\) enum Profile \{"), decl(mouse, r"impl Profile \{"),
                decl(mouse, r"const CLASSIC_PRESET: ", end=r"\];")]
    sources += [func(mouse, name) for name in FUNCTIONS]
    sources += [func(mouse, name, "    ") for name in ("ks", "default_bindings")]
    if "fn trigger_for_seat(" in mouse:
        sources += [func(mouse, "trigger_for_seat")]
        opts.append("has_seat_trigger")
    else:
        closure = match(mouse, r"^    let bound_trigger = .*?^    \};")
        sources += ["fn early_triggers(cfg: &Bindings, keys: &[KeyState], mb: u32) -> (f32, f32) {\n"
                    + closure + "\n    (bound_trigger(cfg.left_trigger_vk, MB_RIGHT), "
                    + "bound_trigger(cfg.right_trigger_vk, MB_LEFT))\n}"]

    if "fn driving_active(" in mouse:
        hud = []
        if "pub enum HudMenuState" in hud_rs:
            opts.append("has_hud")
            hud += [decl(hud_rs, r"pub enum HudMenuState \{"), decl(hud_rs, r"impl HudMenuState \{"),
                    func(hud_rs, "resolve_hud_state")]
            test_name = "resolve_hud_state_handles_unknown_table_and_uninstalled_hook"
            if f"fn {test_name}(" in hud_rs:
                hud += ["#[test]", func(hud_rs, test_name, "    ")]
        else:
            opts.append("has_old_hud")
        # The only shim is the host accumulator clear, outside the assertions.
        hud += ["pub fn clear_motion() {}"]
        sources += ["mod mousehook {\n" + "\n".join(hud) + "\n}",
                    "mod vehicle {\n" + decl(vehicle_rs, r"pub enum Seat \{") + "\n}",
                    func(mouse, "driving_active")]

    if "yield_radio: bool" in func(mouse, "eval_buttons"):
        opts.append("has_radio_latch")
        sources += ["use std::sync::{Mutex, atomic::{AtomicI32, AtomicBool, Ordering}};",
                    func(mouse, "advance_radio_latch")]
        sources += [match(mouse, rf"^static {name}: [^\n]+")
                    for name in ("RAW_DX", "RAW_DY", "WHEEL_ACCUM", "ARMED_AIMING", "RADIO_WHEEL_LATCH")]
        sources += [decl(mouse, r"struct LookFilter \{"),
                    decl(mouse, r"static LOOK_FILTER: Mutex<LookFilter>", end=r"\}\);"),
                    match(mouse, r"^    static MOUSE_TEST_LOCK: [^\n]+"),
                    func(mouse, "discard_motion").replace("pub(super) fn", "fn", 1)]
    elif "wheel_open: bool" in func(mouse, "eval_buttons"):
        opts.append("has_old_wheel_gate")

    if "bit != B" in func(mouse, "eval_buttons"):
        opts.append("classic_ctrl_passes")

    for name in TESTS:
        if f"fn {name}(" in mouse:
            sources += ["#[test]", func(mouse, name, "    ")]

    return "\n\n".join(sources + [(HERE / "cases.rs").read_text()]), opts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=(*REVISIONS, "integrated", "historical"))
    parser.add_argument("--repo", type=Path, default=HERE / "full-history")
    parser.add_argument("--mouse", type=Path, help="Capture the merged mouse.rs on the #3173 ABI")
    parser.add_argument("--label", help="Use a separate output directory for an integration variant")
    parser.add_argument("--compile-only", action="store_true")
    args = parser.parse_args()
    revision = REVISIONS.get(args.variant, "05deae5d95840baa404c05ae0e3dd503e7202cd6"
                             if args.variant == "historical" else REVISIONS["pr3173"])
    assert (args.variant == "integrated") == bool(args.mouse)
    label = args.label or args.variant
    assert re.fullmatch(r"[a-z0-9-]+", label)
    work = HERE / "runs" / label
    work.mkdir(parents=True, exist_ok=True)
    src, opts = generate(*from_ref(args.repo, revision, args.mouse))
    path = work / "fixture.rs"
    path.write_text(src, encoding="utf-8")
    rustc = os.environ.get("RUSTC", str(Path.home() / ".cargo/bin/rustc"))
    binary = work / "fixture"
    flags = [flag for name in opts for flag in ("--cfg", name)]
    status = subprocess.run([rustc, "--edition=2024", "--test", *flags, path, "-o", binary],
                            capture_output=True, text=True)
    (work / "compile.log").write_text(status.stderr, encoding="utf-8")
    if status.returncode:
        print(status.stderr)
        raise SystemExit(status.returncode)
    if args.compile_only:
        return
    env = dict(os.environ)
    env.pop("LARP_WALK_KEY", None)
    test = subprocess.run([binary, "--nocapture", "--test-threads=1"],
                          capture_output=True, text=True, env=env)
    (work / "tests.log").write_text(test.stdout + test.stderr, encoding="utf-8")
    with (work / "cases.tsv").open("w", encoding="utf-8") as output:
        for line in test.stdout.splitlines():
            if line.startswith("INPUT\t"):
                print(line.removeprefix("INPUT\t"), file=output)
    for line in test.stdout.splitlines():
        if line.startswith("test result:"):
            print(f"{label}: {line}")
    raise SystemExit(test.returncode)


if __name__ == "__main__":
    main()
