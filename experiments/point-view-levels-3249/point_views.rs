// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use crate::emit::by_hash::{Lowering, set_test_lowering};
use std::fmt::Write as _;

fn point_shader(loads: bool, listed: bool, opcode: &str) -> HostShader {
    let mut body = vec![s_mov_b32(7, 0x80)];
    body.extend([0x3D << 26 | 0x03 << 18 | 12 << 6 | 6 >> 1, 3 << 25]);
    for (index, word) in [0x92u32, 2 << 20, 1 << 26, 0].into_iter().enumerate() {
        body.extend([s_mov_b32(20 + index as u8, 0xFF), word]);
    }
    if opcode == "constant" {
        body.push(vop1(0x001, 3, 128));
    }
    let op = if opcode == "lz" { 0x27 } else { 0x24 };
    body.extend([0x3C << 26 | op << 18 | 0x108, 1 | 3 << 16 | 5 << 21]);
    let previous = set_test_lowering(Some(Lowering {
        rounded_points: listed,
        ..Lowering::default()
    }));
    let shader = lower::with_host_point_loads(loads, || {
        build_cs_full(&body, true, [1, 1, 1], false, true, None, (|_| {}, |_| {}))
    });
    set_test_lowering(previous);
    shader
}

#[test]
#[ignore = "isolated physical D3D12 min-LOD experiment"]
fn physical_point_view_levels() {
    let output = std::path::PathBuf::from(std::env::var_os("POINT_VIEW_DIR").unwrap());
    let host = device(false).expect("SM6.6 hardware");
    // SAFETY: Query the DXGI adapter associated with the live D3D12 LUID.
    let desc = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        adapter.GetDesc1().unwrap()
    };
    let expected = match std::env::var("POINT_VIEW_GPU").unwrap().as_str() {
        "radeon" => (0x1002, 0x13c0),
        "nvidia" => (0x10de, 0x2d59),
        gpu => panic!("unknown device {gpu}"),
    };
    assert_eq!((desc.VendorId, desc.DeviceId), expected);
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    eprintln!("adapter={:04x}:{:04x}", desc.VendorId, desc.DeviceId);
    let mut rows = String::from("opcode\tlisted\tloads\tmost\tclamp\tgroup\tu\tresult\n");
    let mut coords: Vec<(&str, f32)> = (0..80).map(|x| ("center", (x as f32 + 0.5) / 80.0)).collect();
    coords.extend([("outer", -0.125), ("outer", 1.125)]);
    for n in 1..80 {
        for d in [1024.0, 560.0, 480.0, 256.0] {
            coords.push(("edge", (n as f32 - 1.0 / d) / 80.0));
        }
    }
    let inputs = coords.iter().map(|&(_, x)| {
        [x.to_bits(), 0.5f32.to_bits(), 0.0f32.to_bits(), 32]
    }).collect::<Vec<_>>();
    let mut count = 0;
    for opcode in ["lz", "constant", "dynamic"] {
        for listed in [false, true] {
            for loads in [false, true] {
                let shader = point_shader(loads, listed, opcode);
                let tag = format!("{opcode}-{}-{}", u8::from(listed), u8::from(loads));
                std::fs::write(output.join(format!("{tag}.dxil")), &shader.dxil).unwrap();
                for (most, clamp) in [(0u32, 0.0f32), (0, 1.0), (0, 2.0), (1, 0.0), (2, 0.0)] {
                    let view = Typed {
                        slot: 1,
                        format: DXGI_FORMAT_R32_FLOAT,
                        stride: 0,
                        view: TestView::LevelProbe { width: 80, levels: 3, most, clamp },
                    };
                    let actual = run(&host, &shader, &inputs, Some(view)).unwrap();
                    assert_eq!(actual.len(), inputs.len());
                    for ((group, x), got) in coords.iter().zip(actual) {
                        writeln!(&mut rows, "{opcode}\t{}\t{}\t{most}\t{clamp}\t{group}\t{:08x}\t{got:08x}",
                            u8::from(listed), u8::from(loads), x.to_bits()).unwrap();
                        count += 1;
                    }
                }
            }
        }
    }
    assert_eq!(count, 3 * 2 * 2 * 5 * 398);
    std::fs::write(output.join("values.tsv"), rows).unwrap();
    eprintln!("POINT_LEVELS complete={count}");
}
