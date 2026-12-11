// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use crate::emit::by_hash::{set_test_lowering, Lowering};
use std::fmt::Write;
use std::path::PathBuf;

const LEVELS: u16 = 5;

fn point_shader(listed: bool) -> HostShader {
    set_test_lowering(Some(Lowering { rounded_points: listed, ..Lowering::default() }));
    let mut body = vec![s_mov_b32(7, 0x80)];
    body.extend([0x3D << 26 | 0x03 << 18 | 12 << 6 | 6 >> 1, 3 << 25]);
    // Constant point sampler with TRUNC_COORD clear and LOD limited to 0..4.
    let sampler = [0x92, 4 << 20, 1 << 26, 0x80];
    for (k, word) in sampler.into_iter().enumerate() {
        body.extend([s_mov_b32(20 + k as u8, 0xFF), word]);
    }
    // image_sample_l v0, v[1:3], s[12:19], s[20:23] dmask:0x1 dim:2D
    body.extend([0x3C << 26 | 0x24 << 18 | 0x108, 1 | 3 << 16 | 5 << 21]);
    let shader = build_cs_full(&body, true, [1, 1, 1], false, true, None, |_| {});
    set_test_lowering(None);
    assert_eq!(shader.samplers, [sampler]);
    assert_eq!(shader.static_samplers.len(), 1);
    shader
}

fn axis(class: &str, n: u32, d: u32, is_y: bool) -> f32 {
    let reciprocal = 1.0 / d as f32;
    match class {
        "corner" => n as f32 * reciprocal,
        "corner_group8" => (n & !7) as f32 * reciprocal + (n & 7) as f32 * reciprocal,
        "center" => (n as f32 + 0.5) / d as f32,
        "x_guard" if is_y => n as f32 * reciprocal,
        "y_guard" if !is_y => n as f32 * reciprocal,
        "x_guard" | "y_guard" | "xy_guard" if n > 0 => (n as f32 - 1.0 / 480.0) / d as f32,
        "x_guard" | "y_guard" | "xy_guard" => 0.0,
        _ => unreachable!(),
    }
}

#[test]
#[ignore = "two-dimensional hardware sampling fixture"]
fn track_corner_and_guard_coordinates() {
    let expected_pci = std::env::var("ATLAS_PCI").unwrap();
    let output = PathBuf::from(std::env::var_os("ATLAS_OUTPUT").unwrap());
    let host = device(false).expect("selected physical D3D12 adapter");
    let desc = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        adapter.GetDesc1().unwrap()
    };
    let actual = format!("{:04x}:{:04x}", desc.VendorId, desc.DeviceId);
    assert_eq!(actual, expected_pci);
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    let shaders = [("plain", point_shader(false)), ("listed", point_shader(true))];
    let mut rows = String::from("base_w\tbase_h\tmip\twidth\theight\tclass\tpath\tix\tiy\tu_bits\tv_bits\tmarker\n");
    for (base_w, base_h) in [(160, 96), (192, 80), (157, 93)] {
        let view = Typed { slot: 1, format: DXGI_FORMAT_R32_FLOAT, stride: 0,
            view: TestView::Atlas { width: base_w, height: base_h, levels: LEVELS } };
        for mip in 0..LEVELS {
            let (w, h) = (base_w >> mip, base_h >> mip);
            for class in ["corner", "corner_group8", "center", "x_guard", "y_guard", "xy_guard"] {
                let indices: Vec<_> = (0..w.max(h)).map(|i| (i % w, (i + u32::from(mip) + 3) % h)).collect();
                let input: Vec<_> = indices.iter().map(|&(x, y)| [axis(class, x, w, false).to_bits(),
                    axis(class, y, h, true).to_bits(), f32::from(mip).to_bits(), 32]).collect();
                for (path, shader) in &shaders {
                    let result = run(&host, shader, &input, Some(view)).expect("2-D texture readback");
                    assert_eq!(result.len(), input.len());
                    for ((&(x, y), words), value) in indices.iter().zip(&input).zip(result) {
                        let marker = f32::from_bits(value);
                        assert!(marker.is_finite() && marker >= 0.0 && marker.fract() == 0.0);
                        writeln!(rows, "{base_w}\t{base_h}\t{mip}\t{w}\t{h}\t{class}\t{path}\t{x}\t{y}\t{:08x}\t{:08x}\t{}",
                            words[0], words[1], marker as u32).unwrap();
                    }
                }
            }
        }
    }
    std::fs::write(output, rows).unwrap();
    println!("Verified physical adapter {actual}");
}
