"""Add a test module and full-wave variant of the existing D3D12 fixture."""

from pathlib import Path
import sys


workspace = Path(sys.argv[1])
fixtures = Path(__file__).resolve().parent
fixture = fixtures / "probe.rs"
root = workspace / "crates/larp-shader/src/emit"
test = root / "buffer_tests.rs"
source = test.read_text()
needle = "mod gpu {"
assert source.count(needle) == 1
source = source.replace(needle, needle + "\n    mod med3_dynamic_probe;\n    mod med3_mode_probe;")
start = source.index("    fn run(host: &Host")
end = source.index("    /// [`run`] on the hardware", start)
runner = source[start:end]
for old, new in (
    ("fn run(", "fn run_full_guest_wave("),
    ("typed: Option<Typed>)", "typed: Option<Typed>, width: usize)"),
    ("let n = cases.len() as u64;", "let n = (cases.len() * width) as u64;"),
    ("let target = buffer(device, 256, ", "let target = buffer(device, 4 * width.max(64) as u64, "),
    ("NumElements: 64,", "NumElements: width.max(64) as u32,"),
    ("list.CopyBufferRegion(&back, 4 * i as u64, &target, 0, 4);",
     "list.CopyBufferRegion(&back, 4 * (i * width) as u64, &target, 0, 4 * width as u64);"),
    ("p.cast::<u32>(), cases.len()", "p.cast::<u32>(), cases.len() * width"),
):
    assert runner.count(old) == 1, old
    runner = runner.replace(old, new)

# Reuse the fixture's existing root layout, descriptor binding and synchronization.
test.write_text(source[:end] + runner + source[end:])
module = root / "buffer_tests/gpu/med3_dynamic_probe.rs"
module.parent.mkdir(parents=True, exist_ok=True)
module.write_bytes(fixture.read_bytes())
(module.parent / "med3_mode_probe.rs").write_bytes((fixtures / "static" / "probe.rs").read_bytes())
