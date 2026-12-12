"""Equip the exact PR with the standalone D3D12 test texture and dump."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
rel = Path("crates/larp-shader/src/emit/buffer_tests.rs")
p = Path(sys.argv[1]) / rel
t = p.read_text()
modern = (Path(sys.argv[2]) / rel).read_text()
start = modern.index(
    "                        let desc = D3D12_RESOURCE_DESC {",
    modern.index("TestView::Texture { width, levels } |"),
)
end = modern.index("                        _source.push(tex);", start) + len(
    "                        _source.push(tex);"
)
block = modern[start:end]
block = block.replace("if matches!(t.view, TestView::LevelProbe { .. }) {", "{").replace(
    "} else { 0 };", "};"
)
block = block.replace("if let TestView::LevelProbe { most, clamp, .. } = t.view {", "{")
block = block.replace(
    """                        } else {
                            device.CreateShaderResourceView(&tex, None, at);
                        }""",
    """                        }""",
)
edits = [
    ("mod gpu {", "mod gpu {\n    mod point_views;"),
    (
        "        read: Option<[u32; 2]>,\n    }",
        "        read: Option<[u32; 2]>,\n        probe: Option<(u32, u16, u32, f32)>,\n    }",
    ),
    ("Typed { slot, format, stride, read };", "Typed { slot, format, stride, read, probe: None };"),
    ("            let mut _source = None;", "            let mut _source = Vec::new();"),
    ("                        _source = Some(b);", "                        _source.push(b);"),
    (
        "                match t.read {",
        """                match t.read {
                    _ if t.probe.is_some() => {
                        let (width, levels, most, clamp) = t.probe.unwrap();
"""
        + block
        + "\n                    }",
    ),
]
for a, b in edits:
    assert t.count(a) == 1, a
    t = t.replace(a, b)
p.write_text(t)
q = p.with_suffix("") / "gpu/point_views.rs"
q.parent.mkdir(parents=True, exist_ok=True)
m = (HERE / "point_views.rs").read_text()
m = m.replace("use crate::emit::by_hash::{Lowering, set_test_lowering};\n", "")
m = (
    m[: m.index("    let previous = set_test_lowering")]
    + "    assert!(!listed);\n"
    + m[m.index("    let shader = lower::with_host_point_loads") :]
)
m = m.replace("(|_| {}, |_| {})", "|_| {}").replace("    set_test_lowering(previous);\n", "")
m = m.replace("for listed in [false, true]", "for listed in [false]")
m = m.replace(
    "view: TestView::LevelProbe { width: 80, levels: 3, most, clamp },",
    "read: None,\n                        probe: Some((80, 3, most, clamp)),",
)
m = m.replace("3 * 2 * 2 * 5 * 398", "3 * 2 * 5 * 398")
q.write_text(m)
