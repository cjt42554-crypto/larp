from pathlib import Path
import sys

src = Path(sys.argv[1]).resolve()
p = src / "crates/larp-shader/src/emit/buffer_tests.rs"
t = p.read_text()
edits = [
    ("mod gpu {", "mod gpu {\n    mod point_views;"),
    (
        "        Texture { width: u32, levels: u16 },",
        "        Texture { width: u32, levels: u16 },\n        LevelProbe { width: u32, levels: u16, most: u32, clamp: f32 },",
    ),
    (
        "                    TestView::Texture { width, levels } => {",
        "                    TestView::Texture { width, levels } | TestView::LevelProbe { width, levels, .. } => {",
    ),
    (
        "                                q.cast::<f32>().add(x as usize).write(x as f32);",
        """                                let tag = if matches!(t.view, TestView::LevelProbe { .. }) {
                                    (1 + u32::from(mip)) * 65536
                                } else { 0 };
                                q.cast::<f32>().add(x as usize).write((tag + x) as f32);""",
    ),
    (
        "                        device.CreateShaderResourceView(&tex, None, at);",
        """                        if let TestView::LevelProbe { most, clamp, .. } = t.view {
                            let srv = D3D12_SHADER_RESOURCE_VIEW_DESC {
                                Format: t.format,
                                ViewDimension: D3D12_SRV_DIMENSION_TEXTURE2D,
                                Shader4ComponentMapping: D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING,
                                Anonymous: D3D12_SHADER_RESOURCE_VIEW_DESC_0 {
                                    Texture2D: D3D12_TEX2D_SRV {
                                        MostDetailedMip: most,
                                        MipLevels: u32::from(levels) - most,
                                        PlaneSlice: 0,
                                        ResourceMinLODClamp: clamp,
                                    },
                                },
                            };
                            device.CreateShaderResourceView(&tex, Some(&srv), at);
                        } else {
                            device.CreateShaderResourceView(&tex, None, at);
                        }""",
    ),
]
for old, new in edits:
    assert t.count(old) == 1, old
    t = t.replace(old, new)
p.write_text(t)
f = p.with_suffix("") / "gpu/point_views.rs"
f.parent.mkdir(parents=True, exist_ok=True)
f.write_bytes(Path(__file__).with_name("point_views.rs").read_bytes())
