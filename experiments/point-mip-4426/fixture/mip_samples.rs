use super::*;
use crate::emit::{StaticSampler, UserData};
use std::collections::BTreeMap;
use std::fmt::Write as _;
use std::path::PathBuf;

const WIDTH: u32 = 80;
const LEVELS: u16 = 4;

#[derive(Clone, Copy)]
struct Sample {
    kind: &'static str,
    u: u32,
    lod: u32,
    want_mip: u32,
    want_x: u32,
}

fn guest_shader(words: [u32; 4], zero_lod: bool) -> HostShader {
    // Load s[12:19] from the synthetic view heap and initialize s[20:23].
    let mut body = vec![s_mov_b32(7, 0x80)];
    body.extend([0x3D << 26 | 0x03 << 18 | 12 << 6 | 6 >> 1, 3 << 25]);
    for (index, word) in words.into_iter().enumerate() {
        body.extend([s_mov_b32(20 + index as u8, 0xff), word]);
    }
    // gfx1036 image_sample_lz v0, v[1:2], or image_sample_l v0, v[1:3],
    // s[12:19], s[20:23] dmask:0x1 dim:SQ_RSRC_IMG_2D.
    body.extend([if zero_lod { 0xF09C_0108 } else { 0xF090_0108 }, 0x00A3_0001]);
    let shader = build_cs_full(&body, true, [1, 1, 1], false, true, None, |_| {});
    assert_eq!(shader.samplers, [words]);
    assert_eq!(shader.static_samplers.len(), 1);
    shader
}

fn hlsl_shader(dxil: Vec<u8>, words: [u32; 4]) -> HostShader {
    HostShader {
        stage: HwStage::Cs,
        dxil,
        user_data: (0..4)
            .map(|index| UserData { index, slot: 0, root: RootType::Constants, dword: index })
            .collect(),
        samplers: vec![words],
        static_samplers: vec![StaticSampler::from_words(words)],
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

fn checked_host() -> Host {
    let expected = std::env::var("MIP_ADAPTER").expect("expected DXGI adapter");
    let software = expected == "1414:008c";
    let host = device(software).expect("requested D3D12 adapter");
    let desc = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        adapter.GetDesc1().unwrap()
    };
    let actual = format!("{:04x}:{:04x}", desc.VendorId, desc.DeviceId);
    assert_eq!(actual, expected);
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0, software);
    println!("ADAPTER {actual} flags={:#x}", desc.Flags);
    host
}

#[test]
#[ignore = "standalone point-sampling readback fixture"]
fn sample_mip_matrix() {
    let input = std::fs::read_to_string(std::env::var_os("MIP_INPUT").expect("test input")).unwrap();
    let output = PathBuf::from(std::env::var_os("MIP_OUTPUT").expect("output path"));
    let control = std::env::var_os("MIP_CONTROL").map(|path| std::fs::read(path).unwrap());
    let host = std::env::var_os("MIP_EMIT_ONLY").is_none().then(checked_host);
    let mut groups: BTreeMap<_, Vec<Sample>> = BTreeMap::new();
    for line in input.lines().skip(1) {
        let cells: Vec<_> = line.split('\t').collect();
        let [name, kind, opcode, bias, min, max, u, lod, want_mip, want_x] =
            <[&str; 10]>::try_from(cells).unwrap();
        let group = (name, opcode == "lz", bias.parse::<i32>().unwrap(),
                     min.parse::<u32>().unwrap(), max.parse::<u32>().unwrap());
        groups.entry(group).or_default().push(Sample {
            kind: match kind { "center" => "center", "edge" => "edge", _ => panic!("{kind}") },
            u: u32::from_str_radix(u, 16).unwrap(),
            lod: u32::from_str_radix(lod, 16).unwrap(),
            want_mip: want_mip.parse().unwrap(),
            want_x: want_x.parse().unwrap(),
        });
    }
    assert_eq!(groups.len(), 8);
    let mut readback = String::from("case\tpath\ttype\tu_bits\tlod_bits\tvalue_bits\tmip\tx\twant_mip\twant_x\n");
    for ((name, zero_lod, bias, min, max), samples) in groups {
        let words = [0x92, min | max << 12, 1 << 26 | (bias as u32 & 0x3fff), 0];
        let sampler = StaticSampler::from_words(words);
        assert_eq!(sampler.filter, 0);
        assert_eq!(sampler.min_lod, min as f32 / 256.0);
        assert_eq!(sampler.max_lod, max as f32 / 256.0);
        assert_eq!(sampler.mip_lod_bias, bias as f32 / 256.0);
        assert_eq!(zero_lod, name == "minimum_lod_at_lz");
        assert!(!zero_lod || samples.iter().all(|s| s.lod == 0));
        let guest = guest_shader(words, zero_lod);
        std::fs::write(output.join(format!("{name}.dxil")), &guest.dxil).unwrap();
        let Some(host) = &host else { continue };
        // s3 is a synthetic descriptor displacement of one 32-byte SRV.
        let coords: Vec<_> = samples.iter().map(|s| [s.u, 0.5f32.to_bits(), s.lod, 32]).collect();
        let texture = Typed { slot: 1, format: DXGI_FORMAT_R32_FLOAT, stride: 0, read: None,
                              texture: Some((WIDTH, LEVELS)) };
        let mut shaders = vec![("guest", guest)];
        if let Some(dxil) = &control {
            shaders.push(("dxc", hlsl_shader(dxil.clone(), words)));
        }
        for (path, shader) in shaders {
            let observed = run(host, &shader, &coords, Some(texture)).unwrap_or_else(|e| panic!("{name} {path}: {e}"));
            assert_eq!(observed.len(), samples.len());
            for (s, got) in samples.iter().zip(observed) {
                let value = f32::from_bits(got);
                assert!(value.is_finite() && value >= 0.0 && value.fract() == 0.0, "{name} {path} {got:08x}");
                let mip = value as u32 / 1024;
                let x = value as u32 % 1024;
                assert!(mip < u32::from(LEVELS) && x < WIDTH >> mip, "{name} {path} sentinel {value}");
                writeln!(readback, "{name}\t{path}\t{}\t{:08x}\t{:08x}\t{got:08x}\t{mip}\t{x}\t{}\t{}",
                         s.kind, s.u, s.lod, s.want_mip, s.want_x).unwrap();
            }
        }
    }
    std::fs::write(output.join("readback.tsv"), readback).unwrap();
}
