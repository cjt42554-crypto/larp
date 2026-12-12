// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use std::fmt::Write as _;

fn apply_probe_override(listed: bool) {
    use crate::emit::by_hash::{Lowering, set_test_lowering};
    set_test_lowering(Some(Lowering { rounded_points: listed, ..Lowering::default() }));
}

fn host() -> Host {
    let host = device(false).unwrap();
    let expected = match std::env::var("MIP_TIMING_GPU").unwrap().as_str() {
        "radeon" => (0x1002, 0x13c0),
        "nvidia" => (0x10de, 0x2d59),
        gpu => panic!("unknown target GPU {gpu}"),
    };
    // SAFETY: Read the descriptor of the adapter used by this D3D12 device.
    let desc = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        adapter.GetDesc1().unwrap()
    };
    assert_eq!((desc.VendorId, desc.DeviceId), expected);
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    host
}


fn sampler(address: u32, truncation: bool, x_offset: Option<i32>, listed: bool) -> HostShader {
    apply_probe_override(listed);
    let mut code = vec![s_mov_b32(7, 0x80)];
    code.extend([0x3D << 26 | 0x03 << 18 | 12 << 6 | 6 >> 1, 3 << 25]);
    let sampler = [0x90 | address | u32::from(truncation) << 27, 0, 1 << 26, 0x80];
    for (k, word) in sampler.into_iter().enumerate() {
        code.extend([s_mov_b32(20 + k as u8, 0xFF), word]);
    }
    let op = if let Some(offset) = x_offset {
        code.extend([vop1(1, 3, vgpr(2)), vop1(1, 2, vgpr(1)), vop1(1, 1, 255), offset as u32 & 63]);
        0x37 // image_sample_lz_o
    } else {
        0x27 // image_sample_lz
    };
    code.extend([0x3C << 26 | op << 18 | 0x108, 1 | 3 << 16 | 5 << 21]);
    let shader = build_cs_full(&code, true, [1, 1, 1], false, true, None, (|_| {}, |_| {}));
    assert_eq!(shader.samplers, [sampler]);
    shader
}

fn signed_coordinates(dimension: u32) -> Vec<u32> {
    let w = i32::try_from(dimension).unwrap();
    let mut values = [0.0f32, -0.0, -10.0, 10.0, -8.0, 8.0, -2.0, 2.0, -1.0, 1.0,
        -10.125, 10.125, f32::INFINITY, f32::NEG_INFINITY].into_iter()
        .map(f32::to_bits).collect::<Vec<_>>();
    values.extend([0x0000_0001, 0x8000_0001, 0x0080_0000, 0x8080_0000, 0x7fc0_0001]);
    let boundaries = [
        0, 1, -1, 2, -2, w / 2, -w / 2, w - 1, w, w + 1, 1 - w, -w, -w - 1,
        2 * w, -2 * w, 8 * w, -8 * w,
    ];
    for edge in boundaries {
        let cutoff = (f64::from(edge) - 1.0 / 512.0) / f64::from(w);
        let word = (cutoff as f32).to_bits();
        values.extend([word - 2, word - 1, word, word + 1, word + 2]);
    }
    values.sort_unstable();
    values.dedup();
    values
}

#[test]
#[ignore = "explicit physical addr-mode experiment"]
fn signed_address_modes_preserve_the_selected_cell() {
    let root = std::path::PathBuf::from(std::env::var_os("MIP_TIMING_OUTPUT").unwrap());
    let host = host();
    let mut output = String::from("mode\tdimension\toffset\ttrunc\tlisted\tu\tword\n");
    for (mode, address) in [("wrap", 0), ("mirror", 1), ("clamp", 2), ("mirror_once", 3), ("border", 6)] {
        for offset in [None, Some(-8), Some(7)] {
            for truncation in [false, true] {
                for listed in [false, true] {
                    let shader = sampler(address, truncation, offset, listed);
                    let name = format!("{mode}-{}-{}-{}", offset.unwrap_or(0), u8::from(truncation), u8::from(listed));
                    std::fs::write(root.join(format!("{name}.dxil")), &shader.dxil).unwrap();
                    for dimension in [20, 80, 16384] {
                        let view = Typed {
                            slot: 1,
                            format: DXGI_FORMAT_R32_FLOAT,
                            stride: 0,
                            view: TestView::SignedProbe { width: dimension, levels: 1 },
                        };
                        let coords = signed_coordinates(dimension);
                        let inputs = coords.iter()
                            .map(|&u| [u, 0.5f32.to_bits(), 0.0f32.to_bits(), 32]).collect::<Vec<_>>();
                        let got = run(&host, &shader, &inputs, Some(view))
                            .unwrap_or_else(|error| panic!("{name} dimension={dimension}: {error}"));
                        assert_eq!(got.len(), coords.len());
                        for (u, actual) in coords.into_iter().zip(got) {
                            writeln!(&mut output, "{mode}\t{dimension}\t{}\t{}\t{}\t{u:08x}\t{actual:08x}",
                                offset.unwrap_or(0), u8::from(truncation), u8::from(listed)).unwrap();
                        }
                    }
                }
            }
        }
    }
    std::fs::write(root.join("signed.tsv"), output).unwrap();
}
