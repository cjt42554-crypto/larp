#!/usr/bin/env python3
from pathlib import Path
import argparse


def replace(path, needle, replacement):
    old = path.read_text(encoding="utf-8")
    if old.count(needle) != 1:
        raise SystemExit(f"Expected one matching insertion in {path}")
    path.write_text(old.replace(needle, replacement), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="Disposable source archive")
    args = parser.parse_args()
    hle = args.source / "crates/larp-hle/src/modules"
    settings = hle.parent / "settings"
    gpu = args.source / "crates/larp-gpu/src"
    replace(hle / "lifecycle.rs", 'extern "system" fn window_proc(',
            'pub(super) extern "system" fn window_proc(')
    replace(hle / "gameinput.rs", "mod mouse;", """mod mouse;

#[cfg(all(test, windows))]
#[path = "input_focus_witness.rs"]
mod input_focus_witness;""")
    probe = Path(__file__).with_name("probe.rs").read_text(encoding="utf-8")
    if "pub fn on_alt_enter(consume_enter:" in (gpu / "host.rs").read_text(encoding="utf-8"):
        probe = probe.replace(
            "larp_gpu::on_alt_enter(|borderless|",
            "larp_gpu::on_alt_enter(super::consume_fullscreen_enter, |borderless|",
        )
    (hle / "input_focus_witness.rs").write_text(probe, encoding="utf-8")
    replace(hle.parent / "settings.rs", "mod menu;", """mod menu;
#[cfg(all(test, windows))]
pub(crate) use menu::{input_focus_probe_tab, input_focus_probe_reset_pending, prepare_gamma, gamma_preserved};

#[cfg(all(test, windows))]
pub(crate) fn input_focus_probe_alt_enter_switched(borderless: bool) {
    alt_enter_switched(borderless);
}
""")
    place_tab = "pub(super) struct Place {\n    tab: usize,"
    if place_tab in (settings / "look.rs").read_text(encoding="utf-8"):
        replace(settings / "look.rs", place_tab, place_tab.replace("tab:", "pub(super) tab:"))
    place_reset = "    /// Asking whether to reset the tab's options to their defaults.\n    ask_reset: bool,"
    replace(settings / "look.rs", place_reset, place_reset.replace("ask_reset:", "pub(super) ask_reset:"))
    with (settings / "menu.rs").open("a", encoding="utf-8") as menu:
        menu.write("""

#[cfg(all(test, windows))]
pub(crate) fn input_focus_probe_tab() -> (bool, usize) {
    let guard = state();
    let s = guard.as_ref().expect("isolated settings loaded");
    assert!(!classic(s), "isolated settings must exercise the new look");
    (s.menu.open, s.menu.look.tab)
}

#[cfg(all(test, windows))]
pub(crate) fn prepare_gamma() {
    let mut guard = state();
    let s = guard.as_mut().expect("isolated settings loaded");
    assert!(s.menu.open && !classic(s));
    assert_eq!(s.path, std::env::current_dir().unwrap().join("isolated-focus-settings.ini"));
    // Exercise the first tab (Display) with a genuine non-default option.
    s.menu.look.tab = 0;
    let index = s.opts.iter().position(|o| o.def.key == "gamma").expect("gamma on Display");
    assert!(s.opts[index].env.is_none());
    let pick = s.opts[index].def.choices.iter().position(|c| c.text == "11").expect("gamma pick");
    change(s, index, Some(pick));
}

#[cfg(all(test, windows))]
pub(crate) fn gamma_preserved() -> bool {
    let guard = state();
    let s = guard.as_ref().expect("isolated settings loaded");
    let opt = s.opts.iter().find(|o| o.def.key == "gamma").unwrap();
    let chosen = opt.wanted.map_or("default", |i| opt.def.choices[i].text);
    let text = std::fs::read_to_string(&s.path).expect("temporary settings file");
    let parsed = file::File::parse(&text);
    let saved = parsed.entries().filter(|e| e.key == "gamma").last().expect("persisted gamma");
    assert_eq!(saved.value, chosen, "saved gamma must match the live menu choice");
    assert!(matches!(chosen, "11" | "default"));
    chosen == "11"
}

#[cfg(all(test, windows))]
pub(crate) fn input_focus_probe_reset_pending() -> bool {
    let guard = state();
    guard.as_ref().expect("isolated settings loaded").menu.look.ask_reset
}
""")
    replace(gpu / "host.rs", 'extern "system" fn window_proc(', """
/// Connects the isolated integration fixture to the real presenter WndProc.
#[doc(hidden)]
pub fn input_focus_probe_presenter(
    hwnd: *mut std::ffi::c_void, message: u32, wparam: usize, lparam: isize,
) -> isize {
    window_proc(HWND(hwnd), message, WPARAM(wparam), LPARAM(lparam)).0
}

/// Marks a fixture-owned HWND as the production Alt+Enter target.
#[doc(hidden)]
pub fn input_focus_probe_shown_in(hwnd: *mut std::ffi::c_void) {
    SHOWN_IN.store(hwnd as usize, Ordering::Release);
}

extern "system" fn window_proc(""")
    replace(gpu / "lib.rs", "pub use hostmem::title_wc_heap;",
            """#[cfg(windows)]
pub use host::{input_focus_probe_presenter, input_focus_probe_shown_in};
pub use hostmem::title_wc_heap;""")


if __name__ == "__main__":
    main()
