# SPDX-License-Identifier: GPL-3.0-or-later
"""Collect exact Rust and shell excerpts from the selected Git tree."""
from pathlib import Path
import subprocess
import sys


REF = "b4f5949d428947883898a41889495741b4473550"
OPTIONS_PR = "496e1de90d7caca862964ba46108ed923e35ced6"
repo = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2])


def source(p, ref=REF):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{ref}:{p}"], text=True)


def cut(src, begin, end):
    start = src.index(begin)
    return src[start:src.index(end, start + len(begin))]


hle = source("crates/larp-hle/src/settings.rs")
game = source("crates/larp-game/src/settings.rs")
menu = source("crates/larp-hle/src/settings/menu.rs")
look = source("crates/larp-hle/src/settings/look.rs")
frame = source("crates/larp-gpu/src/frame.rs")
run = source("linux/run.sh")
common = source("linux/common.sh")
file = source("crates/larp-hle/src/settings/file.rs")
older = source("linux/run.sh", REF + "^")

launch_line = 'export LARP_FRAME_RATE="${LARP_FRAME_RATE:-60}"'
assert run.splitlines().count(launch_line) == older.splitlines().count(launch_line) == 1
assert "larp_load_config \"$REPO_ROOT\"" in run
assert 'Item::Opt(o) if s.opts[o].env.is_none() => Some((' in look
assert '(Some((text, _)), _) =>' in menu and "Tone::Fixed" in menu
assert 'let value = with_size(s, opt, opt.wanted, opt.display_text(opt.wanted));' in look

(out / "game-settings.rs").write_text(
    cut(game, "pub const BLOCK_SIZE:", "const FOV:") +
    cut(game, "const fn field(", "const fn untested(") +
    cut(game, "pub const RENAMED_KEYS:", "pub const SETTINGS:") +
    "pub const SETTINGS: &[Setting] = &[\n" +
    cut(game, '    Setting {\n        key: "frame_rate",', "    Setting {") +
    "];\n"
)
(out / "config-file.rs").write_text(cut(file, "use larp_game::settings", "/// When a change takes effect"))
(out / "linux-excerpt.sh").write_text(cut(common, "larp_load_dirs() {", "\nlarp_load_config()") + "\nlarp_load_dirs\n" + launch_line + "\n")
options_common = source("linux/common.sh", OPTIONS_PR)
options_run = source("linux/run.sh", OPTIONS_PR)
(out / "linux-2242-excerpt.sh").write_text(
    cut(options_common, "larp_load_dirs() {", "\nlarp_load_config()") +
    cut(options_common, "larp_options_ini() {", "\nlarp_find_proton()") +
    "\nlarp_load_dirs\n" +
    cut(options_run, 'OPTIONS_FRAME_RATE="$(larp_options_ini', '\nOPTIONS_STREAM_BUDGET=')
)
(out / "cap-source.rs").write_text("\n".join([
    cut(hle, "type Pick =", "\nstruct State"),
    cut(hle, "fn output_size_alias", "/// Gives the layer the value"),
    cut(hle, "fn display_choice(", "fn ours_status("),
    cut(hle, "fn save(path:", "/// Reads the settings file"),
    cut(hle, "unsafe fn read(", "/// At the entry of `frame_settings_mgr_update"),
]))
(out / "change.rs").write_text(cut(menu, "pub(super) fn change(", "/// Words / characters of"))
hand_over = cut(hle, "unsafe fn hand_over(", "/// Resolves the legacy UI surface size")
(out / "handover-body.rs").write_text("{\n" + cut(hand_over, "    let mut given", "    QUEUED.store") + "\n    given\n}\n")
ctor = cut(hle, "    let file = file::File::parse(&text);", "    let set: Vec<String>")
(out / "load-body.rs").write_text("fn load_frame_rate(path: PathBuf, text: String) -> State {\n" + ctor +
    "\n    State {path, file, opts, applied: false, live: true}\n}\n")
(out / "clock.rs").write_text(
    "use std::sync::{Mutex, atomic::{AtomicU32, AtomicU64, Ordering}};\n"
    "use std::time::{Duration, Instant};\n"
    "type HRESULT = i32; type This = usize; const S_OK: i32 = 0;\n"
    + cut(frame, "const SIXTIETH:", "static FRAME:") +
    cut(frame, "fn clock()", "/// Device method: events are scheduled") +
    cut(frame, "static LAST:", "\nfn last(") +
    "\npub fn init_clock() { set_interval(0, 0, 16_667, 1, 0); }\n"
    "pub fn interval_ns() -> u128 { clock_interval().as_nanos() }\n"
)
