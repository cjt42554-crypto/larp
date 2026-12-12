"""Extract the patched call sites for a synthetic host and device backend."""
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
MODULES = HERE.parent / "patched/crates/larp-hle/src/modules"


def section(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


gameinput = (MODULES / "gameinput.rs").read_text()
playstation = (MODULES / "gameinput/playstation.rs").read_text()
sdl = (MODULES / "gameinput/sdl.rs").read_text()
snippet = {
    "__PROBE_PATH__": json.dumps(str(MODULES / "gameinput/rumble_probe.rs")),
    "__ENTRY__": section(gameinput, 'extern "system" fn set_rumble(', 'extern "system" fn unsupported<'),
    "__HUB_RUMBLE__": section(gameinput, "    fn rumble(&self) {", "    fn state(&self)"),
    "__SDL_RUMBLE__": section(sdl, "    fn rumble(&mut self) {", "    /// Closes the pads"),
    "__SONY__": section(playstation, "#[derive(Clone, Copy, Debug, PartialEq, Eq)]\npub(super) enum Sony", "\nimpl Sony"),
    "__TRIGGERS__": section(playstation, "pub(super) type Trigger", "\n/// Real adaptive-trigger"),
    "__CRC__": section(playstation, "fn crc32(", "\n/// The output report"),
    "__REPORT__": section(playstation, "pub(super) fn rumble_report_with_lightbar(", "\n/// Builds the shutdown output report"),
    "__BEFORE_NATIVE_WRITE__": section(
        playstation,
        '                let report = rumble_report_with_lightbar(\n                    kind,',
        '                if !write(handle, wrote, &report)',
    ),
}

template = (HERE / "template.rs").read_text()
for marker, value in snippet.items():
    assert template.count(marker) == 1, marker
    template = template.replace(marker, value)
(HERE / "src/main.rs").write_text(template)
