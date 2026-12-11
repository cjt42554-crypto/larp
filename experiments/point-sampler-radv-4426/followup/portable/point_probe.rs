// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use crate::emit::{StaticSampler, UserData};
use std::fmt::Write as _;
use std::path::PathBuf;

const WIDTH: u32 = 80;
const LEVELS: u16 = 3;

#[derive(Clone, Copy)]
struct Setup {
    name: &'static str,
    lz: bool,
    lod: f32,
    bias: u32,
    min: u32,
    max: u32,
    mip: u32,
}

fn translation(setup: Setup, listed: bool) -> HostShader {
    apply_probe_override(listed);
    let mut body = vec![s_mov_b32(7, 0x80)];
    body.extend([0x3D << 26 | 0x03 << 18 | 12 << 6 | 6 >> 1, 3 << 25]);
    for (k, word) in words(setup).into_iter().enumerate() {
        body.extend([s_mov_b32(20 + k as u8, 0xFF), word]);
    }
    let op = if setup.lz { 0x27 } else { 0x24 };
    body.extend([0x3Cu32 << 26 | op << 18 | 0x108, 1 | 3 << 16 | 5 << 21]);
    let shader = build_cs_full(&body, true, [1, 1, 1], false, true, None, |_| {});
    assert_eq!(shader.samplers, [words(setup)]);
    assert_eq!(shader.static_samplers.len(), 1);
    shader
}

fn words(setup: Setup) -> [u32; 4] {
    [0x92, setup.min << 8 | setup.max << 20, 1 << 26 | setup.bias, 0x80]
}

fn hlsl(dxil: &[u8], setup: Setup) -> HostShader {
    let words = words(setup);
    let sampler = StaticSampler::from_words(words);
    assert_eq!(sampler.filter, 0);
    assert_eq!(sampler.mip_lod_bias, setup.bias as f32 / 256.0);
    assert_eq!(sampler.min_lod, setup.min as f32);
    assert_eq!(sampler.max_lod, setup.max as f32);
    HostShader {
        stage: HwStage::Cs,
        dxil: dxil.to_vec(),
        user_data: (0..4)
            .map(|index| UserData { index, slot: 0, root: RootType::Constants, dword: index })
            .collect(),
        samplers: vec![words],
        static_samplers: vec![sampler],
        root_cbvs: Vec::new(),
        root_srvs: Vec::new(),
        root_uavs: Vec::new(),
        root_indexed_views: Vec::new(),
        half_views: Vec::new(),
        half_accesses: 0,
        lds_meetings: [0; 2],
        constant_reads: Vec::new(),
        slot_views: Vec::new(),
    }
}

fn host() -> Host {
    let expected = std::env::var("POINT_PROBE_PCI").unwrap();
    let software = expected == "1414:008c";
    let host = device(software).expect("a D3D12 adapter");
    let desc = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        adapter.GetDesc1().unwrap()
    };
    let actual = format!("{:04x}:{:04x}", desc.VendorId, desc.DeviceId);
    assert_eq!(actual, expected);
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0, software);
    apply_probe_host(desc.VendorId == 0x10de);
    println!("POINT_PROBE {actual} flags={:#x}", desc.Flags);
    host
}

fn coordinates(width: u32) -> Vec<(&'static str, f32)> {
    let w = width as f32;
    let mut rows = (0..width)
        .map(|n| ("edge", n as f32 * (1.0f32 / w)))
        .collect::<Vec<_>>();
    for n in 1..width {
        for (label, denominator) in [("below1024",1024.0),("below560",560.0),("below480",480.0),("below256",256.0)] {
            rows.push((label, (n as f32 - 1.0 / denominator) / w));
        }
        let tie = ((f64::from(n) - 1.0 / 512.0) / f64::from(width)) as f32;
        rows.push(("tie_prev", f32::from_bits(tie.to_bits() - 1)));
        rows.push(("tie_nearest", tie));
        rows.push(("tie_next", f32::from_bits(tie.to_bits() + 1)));
        rows.push(("center", (n as f32 - 0.5) / w));
    }
    rows
}

#[test]
#[ignore = "standalone fixture; requires a selected D3D12 device and DXC control"]
fn point_boundary_replay() {
    let root = PathBuf::from(std::env::var_os("POINT_PROBE_OUTPUT").unwrap());
    let dxc = std::fs::read(std::env::var_os("POINT_PROBE_DXC").unwrap()).unwrap();
    let shifted = std::fs::read(std::env::var_os("POINT_PROBE_DXC_SHIFT").unwrap()).unwrap();
    let centered = std::fs::read(std::env::var_os("POINT_PROBE_DXC_CENTER").unwrap()).unwrap();
    let host = host();
    let view = Typed {
        slot: 1, format: DXGI_FORMAT_R32_FLOAT, stride: 0,
        view: TestView::MipProbe { width: WIDTH, levels: LEVELS },
    };
    let mut output = String::from("setup\tpath\tclass\tu\twidth\tlod\tbias256\tmin_mip\tmax_mip\tselected_mip\tselected_x\texpected_mip\texpected_x\n");
    for setup in [
        Setup { name: "l0", lz: false, lod: 0.0, bias: 0, min: 0, max: 2, mip: 0 },
        Setup { name: "l2", lz: false, lod: 2.0, bias: 0, min: 0, max: 2, mip: 2 },
        Setup { name: "lhalf", lz: false, lod: 0.5, bias: 0, min: 0, max: 2, mip: 1 },
        Setup { name: "l_bias", lz: false, lod: 0.0, bias: 512, min: 0, max: 2, mip: 2 },
        Setup { name: "l_min", lz: false, lod: 0.0, bias: 0, min: 2, max: 2, mip: 2 },
        Setup { name: "l_max", lz: false, lod: 2.0, bias: 0, min: 0, max: 1, mip: 1 },
        Setup { name: "l_view", lz: false, lod: 8.0, bias: 0, min: 0, max: 12, mip: 2 },
        Setup { name: "lz0", lz: true, lod: 0.0, bias: 0, min: 0, max: 2, mip: 0 },
        Setup { name: "lz_bias", lz: true, lod: 0.0, bias: 512, min: 0, max: 2, mip: 2 },
        Setup { name: "lz_min", lz: true, lod: 0.0, bias: 0, min: 2, max: 2, mip: 2 },
    ] {
        let width = WIDTH >> setup.mip;
        let coords = coordinates(width);
        let mut variants = vec![
            ("guest_plain", translation(setup, false), 32),
            ("guest_listed", translation(setup, true), 32),
        ];
        if std::env::var_os("POINT_PROBE_CONTROLS").is_some() {
            variants.extend([
                ("dxc_plain", hlsl(&dxc, setup), setup.mip),
                ("dxc_shifted", hlsl(&shifted, setup), setup.mip),
                ("dxc_center", hlsl(&centered, setup), setup.mip),
            ]);
        }
        for (path, shader, fourth) in variants {
            std::fs::write(root.join(format!("{}-{path}.dxil", setup.name)), &shader.dxil).unwrap();
            let inputs = coords.iter().map(|&(_, u)| [u.to_bits(), 0.5f32.to_bits(), setup.lod.to_bits(), fourth]).collect::<Vec<_>>();
            let got = run(&host, &shader, &inputs, Some(view)).unwrap_or_else(|e| panic!("{} {path}: {e}", setup.name));
            assert_eq!(coords.len(), got.len());
            for ((class, u), word) in coords.iter().copied().zip(got) {
                let val = f32::from_bits(word);
                assert!(val.is_finite() && val >= 0.0 && val.fract() == 0.0);
                let mip = val as u32 / 1024;
                let x = val as u32 % 1024;
                assert!(mip < u32::from(LEVELS) && x < (WIDTH >> mip));
                let scaled = f64::from(u) * f64::from(width);
                let expect = ((scaled * 256.0).round_ties_even() / 256.0).floor() as u32;
                writeln!(output, "{}\t{path}\t{class}\t{:08x}\t{width}\t{}\t{}\t{}\t{}\t{mip}\t{x}\t{}\t{expect}",
                    setup.name, u.to_bits(), setup.lod, setup.bias, setup.min, setup.max, setup.mip).unwrap();
            }
        }
    }
    std::fs::write(root.join("readback.tsv"), output).unwrap();
}
