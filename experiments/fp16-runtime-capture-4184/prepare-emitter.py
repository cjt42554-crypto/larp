from pathlib import Path
import sys

study = Path(__file__).resolve().parent
checkout = Path(sys.argv[1]).resolve()
crate = checkout / "crates/larp-shader"
fixture = study / "emitter-fixture.rs"
(crate / "fp16_wave_probe_fixture.rs").write_bytes(fixture.read_bytes())
path = crate / "src/emit/buffer_tests.rs"
source = path.read_text()
opening = "mod gpu {\n"
hook = """
    mod fp16_wave_probe_fixture {
        include!(concat!(env!("CARGO_MANIFEST_DIR"), "/fp16_wave_probe_fixture.rs"));
    }
"""
assert source.count(opening) == 1
if hook not in source:
    path.write_text(source.replace(opening, opening + hook))
