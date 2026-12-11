#!/usr/bin/env python3
"""Keep the production SDL tick, connection, sampling and rumble code under test."""

from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


def one(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new, 1)


def common(source):
    text = source.read_text()
    constants = section(text, "const MENU: u32", "const FALLBACK: usize")
    pad = section(text, "/// A gamepad reading", "fn maps_keys() -> bool {")
    packets = section(text, "/// Per host slot: the times", "fn fallback(")
    lock = section(text, "fn lock<T: ?Sized>", "\n\n// SAFETY: the back pointers")
    host = text.split("mod host {\n", 1)[1]
    buttons = section(host, "    const BUTTONS: [(u16, u32); 14]", "    ];") + "    ];\n"
    xinput = section(host, "    /// Our button bits as XInput's", "\n\n    ///")
    return "\n".join((constants, pad, packets, lock)), "\n".join((buttons, xinput))


def adapt_sdl(text, role):
    text = one(text, "use std::os::windows::ffi::OsStrExt;\n", "")
    text = one(text, "use std::time::{Duration, Instant};", "use std::time::Duration;\nuse crate::{FixtureInstant as Instant, larp_tracy, tracing};")
    imports = section(text, "use windows_sys::Win32::System::LibraryLoader", "use super::{")
    text = one(text, imports, "")
    loader = section(text, "    fn load() -> Result<(Api, PathBuf), String> {", "    /// SDL's message")
    text = one(text, loader, '''    fn load() -> Result<(Api, PathBuf), String> {
        #[cfg(real_sdl)]
        { Ok((Api::bind(crate::real_sdl_symbol)?, PathBuf::from("libSDL3.so.0"))) }
        #[cfg(not(real_sdl))]
        { panic!("actual SDL is excluded in the programmable-backend tests") }
    }

''')
    pump = section(text, "fn pump() {", "#[cfg(test)]\nmod tests")
    text = one(text, pump, "fn pump() {\n    #[cfg(not(cpu_bench))]\n    crate::record_pump();\n}\n\n")
    # Keep the upstream tests in the snapshot. The runner filters to new integration cases.
    text += '\n#[cfg(test)]\n#[path = "../../integration.rs"]\nmod lifecycle;\n'
    text += '\n#[cfg(all(test, real_sdl))]\n#[path = "../../virtual_sdl.rs"]\nmod virtual_sdl;\n'
    production_input = section(text, "impl Thread<'_> {", "/// The messages of this thread's windows")
    # The changes above are adaptors around the production Thread implementation.
    raw = (ROOT / f"src-{role}" / "sdl.rs").read_text()
    assert production_input == section(raw, "impl Thread<'_> {", "/// The messages of this thread's windows")
    assert section(text, "impl Source for Sdl {", "/// Starts SDL on a thread") == section(raw, "impl Source for Sdl {", "/// Starts SDL on a thread")
    assert section(text, "    fn gamepads(&self)", "/// A C string of SDL's") == section(raw, "    fn gamepads(&self)", "/// A C string of SDL's")
    return text


if __name__ == "__main__":
    top = ROOT / "generated"
    top.mkdir(exist_ok=True)
    guest, xinput = common(ROOT / "src-base/gameinput.rs")
    (top / "common.rs").write_text(guest)
    (top / "xinput.rs").write_text(xinput)
    for role in ("base", "head"):
        source = ROOT / f"src-{role}" / "sdl.rs"
        folder = top / role
        folder.mkdir(exist_ok=True)
        (folder / "sdl.rs").write_text(adapt_sdl(source.read_text(), role))
        print(f"{role} sdl.rs {sha256(source.read_bytes()).hexdigest()}")
