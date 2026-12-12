#!/usr/bin/env python3
"""Expose production window procedures only in an isolated source snapshot."""

from pathlib import Path
import sys


def replace(path: Path, find: str, substitute: str):
    text = path.read_text()
    if text.count(find) != 1:
        raise SystemExit(f"Expected one fixture insertion in {path}")
    path.write_text(text.replace(find, substitute))


root = Path(sys.argv[1])
hle = root / "crates/larp-hle/src/modules"
gpu = root / "crates/larp-gpu/src"
replace(hle / "lifecycle.rs", 'extern "system" fn window_proc(',
        'pub(super) extern "system" fn window_proc(')
replace(hle / "gameinput.rs", "mod mouse;", """
mod mouse;

#[cfg(all(test, windows))]
#[path = "keyboard_cpu_witness.rs"]
mod keyboard_cpu_witness;""".lstrip())
(hle / "keyboard_cpu_witness.rs").write_bytes(Path(__file__).with_name("probe.rs").read_bytes())
replace(gpu / "host.rs", 'extern "system" fn window_proc(', '''
#[doc(hidden)]
pub fn keyboard_cpu_probe_presenter(
    hwnd: *mut std::ffi::c_void, msg: u32, wparam: usize, lparam: isize,
) -> isize {
    window_proc(HWND(hwnd), msg, WPARAM(wparam), LPARAM(lparam)).0
}

extern "system" fn window_proc('''.lstrip())
replace(gpu / "lib.rs", "pub use hostmem::title_wc_heap;", """
#[cfg(windows)]
pub use host::keyboard_cpu_probe_presenter;
pub use hostmem::title_wc_heap;""".lstrip())
