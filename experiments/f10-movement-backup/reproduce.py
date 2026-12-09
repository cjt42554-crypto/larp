#!/usr/bin/env python3
"""Run the pinned production binding and settings round trip without a title."""

import argparse
import os
import pathlib
import subprocess
import tempfile


def section(source, start, end):
    offset = source.index(start)
    return source[offset:source.index(end, offset)]


def block(source, declaration, end="\n}\n"):
    return section(source, declaration, end) + end


def declarations(source, prefixes):
    return [next(line for line in source.splitlines() if line.startswith(prefix)) for prefix in prefixes]


def mouse_code(mouse, gameinput):
    constants = declarations(gameinput, [
        f"const {name}:" for name in (
            "MENU", "VIEW", "A", "B", "X", "Y", "UP", "DOWN", "LEFT", "RIGHT",
            "LEFT_SHOULDER", "RIGHT_SHOULDER", "LEFT_STICK", "RIGHT_STICK",
        )
    ]) + declarations(mouse, [
        f"const MB_{name}:" for name in ("LEFT", "RIGHT", "MIDDLE", "X1", "X2")
    ]) + declarations(mouse, ["pub(crate) const MIN_SENS:", "pub(crate) const MAX_SENS:"])
    profile_helpers = (
        "walk_keys", "key_list", "build_bindings", "upsert_ini_key", "save_atomic", "mutate_and_save",
        "binding_key_names", "remove_ini_keys", "has_binding", "preset_entries", "with_preset_additions",
        "matches_preset", "matches_previous_classic", "matches_classic_before_drag_update", "infer_profile",
        "load_profile", "set_profile_entry", "mark_custom", "apply_profile_to",
    )
    public_functions = ("parse_ini_text", "format_binding", "binding_text", "clean_binding", "import_controls", "profile")
    code = constants + [
        block(gameinput, "struct KeyState"),
        block(mouse, "fn key_held("), block(mouse, "fn bound_vk_held("), block(mouse, "fn any_bound_vk_held("),
        section(mouse, "#[derive(Clone, Copy, PartialEq, Eq)]\npub enum ControlsMode", "pub fn mnk_enabled("),
        section(mouse, "#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]\n#[repr(u8)]\npub enum AutoCenterMode", "static VEHICLE_AUTO_CENTER_MODE:"),
        section(mouse, "#[derive(Clone, Copy, Debug)]\npub(crate) struct ControlMeta", "/// The keys that fly an aircraft"),
        block(mouse, "#[derive(Clone, Debug, Default, PartialEq)]\nstruct FlightBinds"),
        block(mouse, "#[derive(Clone, Debug, PartialEq)]\nstruct Bindings"),
        block(mouse, "struct LiveStore"),
        block(mouse, "#[derive(Default)]\npub(crate) struct ControlsImport"),
        block(mouse, "#[derive(Clone, Copy, Debug, PartialEq, Eq)]\npub(crate) enum Profile"),
        block(mouse, "impl Profile {"),
        block(mouse, "const CLASSIC_PRESET:", "\n];\n"),
        block(mouse, "const PRESET_ADDITIONS:", "\n];\n"),
        block(mouse, "const PREVIOUS_CLASSIC_FLIGHT:", "\n];\n"),
        block(mouse, "fn parse_vk("), block(mouse, "fn vk_name("),
    ] + [block(mouse, f"fn {name}(") for name in profile_helpers] + [
        block(mouse, f"pub(crate) fn {name}(") for name in public_functions
    ]
    if "fn format_key_list(" in mouse:
        code.append(block(mouse, "fn format_key_list("))
    return "\n".join(code)


def export_code(source):
    constants = declarations(source, [
        f"const {name}:" for name in ("FORMAT", "VERSION", "HEADER", "SETTINGS_SECTION", "MENU_SECTION", "CONTROLS_SECTION")
    ])
    controls_section = section(source, "match l.key.as_str() {\n                \"profile\"", "\n            },\n            _ => plan.ignored.push(name),")
    return "\n".join(constants + [
        block(source, "#[derive(Clone, Debug, PartialEq, Eq)]\npub(super) struct Entry"),
        block(source, "fn entry("), block(source, "pub(super) fn render("),
        block(source, "#[derive(Debug, PartialEq, Eq)]\npub(super) struct Line"),
        block(source, "pub(super) fn parse("), block(source, "fn flag("), block(source, "fn not_a_value("),
        "pub(crate) fn snapshot_bindings() -> String {\n"
        "    let profile = mouse::profile();\n"
        "    let mut out = vec![entry(CONTROLS_SECTION, \"profile\", profile.as_str())];\n"
        + section(source, "    if profile == Profile::Custom {", "\n    out.retain(")
        + "\n    render(&out)\n}\n",
        "#[derive(Default)]\nstruct Plan { controls: ControlsImport, ignored: Vec<String>, skipped: Vec<(String, String)> }\n"
        "pub(crate) fn apply_bindings(text: &str) {\n"
        "    let mut plan = Plan::default();\n"
        "    for l in parse(text).unwrap().into_iter().filter(|l| l.section == CONTROLS_SECTION) {\n"
        "        let name = l.key.clone();\n"
        "        let bad = |p: &mut Plan| not_a_value(p, &name, &l.value);\n"
        + controls_section
        + "\n        }\n    }\n"
        "    assert!(plan.ignored.is_empty() && plan.skipped.is_empty());\n"
        "    mouse::import_controls(&plan.controls).unwrap();\n}\n",
    ])


HOST = r"""
use std::{collections::HashMap, path::{Path, PathBuf}, sync::{Arc, Mutex, OnceLock}};

static STORE: OnceLock<Mutex<LiveStore>> = OnceLock::new();
fn store() -> &'static Mutex<LiveStore> { STORE.get().unwrap() }
fn sync_atomics(_: &LiveStore) {}

pub(crate) fn install(path: PathBuf, text: String) {
    let mut raw_text = text;
    let mut entries = parse_ini_text(&raw_text);
    let profile = load_profile(&mut raw_text, &mut entries);
    let bindings = Arc::new(build_bindings(&entries));
    let state = LiveStore {
        path, raw_text, entries, bindings, profile, sens: 1.0, invert_y: false,
        wheel_invert: false, vehicle_auto_center: AutoCenterMode::default(),
        keyboard_driving: false, enabled: true,
    };
    if let Some(existing) = STORE.get() {
        *existing.lock().unwrap() = state;
    } else {
        assert!(STORE.set(Mutex::new(state)).is_ok());
    }
}

pub(crate) fn movement() -> [Vec<u8>; 4] {
    let g = store().lock().unwrap();
    let c = &g.bindings;
    [c.move_up.clone(), c.move_down.clone(), c.move_left.clone(), c.move_right.clone()]
}

pub(crate) fn moves_up(vk: u8, mouse_buttons: u32) -> bool {
    let g = store().lock().unwrap();
    let keys = if vk == 0 { vec![] } else {
        vec![KeyState { scan_code: 0, code_point: 0, virtual_key: vk, dead_key: false }]
    };
    any_bound_vk_held(&keys, mouse_buttons, &g.bindings.move_up)
}
"""


RUN = r"""
fn main() {
    let mut args = std::env::args_os().skip(1);
    let input = std::path::PathBuf::from(args.next().unwrap());
    let destination = std::path::PathBuf::from(args.next().unwrap());
    let original = std::fs::read_to_string(input).unwrap();
    mouse::install(destination.clone(), original.clone());
    assert_eq!(mouse::profile(), mouse::Profile::Custom);
    let before = mouse::movement();
    assert_eq!(before, [vec![0x26, 0x05], vec![], vec![b'A', 0x25], vec![b'D']]);
    assert!(mouse::moves_up(0x26, 0) && mouse::moves_up(0, 1 << 3));
    assert!(!mouse::moves_up(b'W', 0));
    let shown = ["move_up", "move_down", "move_left", "move_right"].map(mouse::format_binding);
    let backup = export::snapshot_bindings();
    std::fs::write(destination.with_extension("backup.ini"), &backup).unwrap();
    println!("before\t{before:?}\nF10\t{shown:?}");
    for line in backup.lines().filter(|line| line.starts_with("move_")) { println!("export\t{line}"); }
    export::apply_bindings(&backup);
    let saved = std::fs::read_to_string(&destination).unwrap();
    assert!(saved.contains("jump = J") && saved.contains("# A control without a legacy alias"));
    for key in ["moveup", "movedown", "moveleft", "moveright"] {
        assert!(!mouse::parse_ini_text(&saved).contains_key(key));
    }
    let after_import = mouse::movement();
    mouse::install(destination, saved);
    let after_restart = mouse::movement();
    println!("after import\t{after_import:?}\nafter reload\t{after_restart:?}");
    assert_eq!(after_import, after_restart);
    assert_eq!(before, after_restart, "F10 backup changed the active movement keys");
    assert_eq!(shown, ["Up, Mouse4", "(unbound)", "A, Left", "D"]);
    assert!(mouse::moves_up(0x26, 0) && mouse::moves_up(0, 1 << 3));
    assert!(!mouse::moves_up(b'W', 0));
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=pathlib.Path, help="checkout or archive at the pinned revision")
    parser.add_argument("--mouse", type=pathlib.Path, help="candidate replacement for its mouse.rs")
    parser.add_argument("--rustc", default="rustc", help="path to a Rust compiler supporting the project source")
    args = parser.parse_args()
    base = args.source / "crates/larp-hle/src"
    mouse = (args.mouse or base / "modules/gameinput/mouse.rs").read_text()
    gameinput = (base / "modules/gameinput.rs").read_text()
    settings = (base / "settings/share.rs").read_text()
    harness = "#![allow(dead_code)]\nmod mouse {\n" + HOST + mouse_code(mouse, gameinput) + "\n}\n"
    harness += "mod export {\nuse super::mouse::{self, AutoCenterMode, ControlsImport, Profile};\n" + export_code(settings) + "\n}\n" + RUN
    local = pathlib.Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="run-", dir=local) as temporary:
        build = pathlib.Path(temporary)
        code = build / "fixture.rs"
        code.write_text(harness)
        program = build / "fixture"
        subprocess.run([args.rustc, "--edition=2024", str(code), "-o", str(program)], check=True)
        clean_env = os.environ.copy()
        for variable in ("LARP_WALK_KEY", "LARP_CONTROLS", "DARNER_CONTROLS"):
            clean_env.pop(variable, None)
        result = subprocess.run([program, local / "controls.ini", build / "controls.ini"], env=clean_env, check=False)
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
