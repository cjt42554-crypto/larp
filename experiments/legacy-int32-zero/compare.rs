//! Side-by-side translation checks and physical readback of integer pairs.
//! Run each ignored test in a fresh process to keep host flags isolated.
use super::*;
use std::hint::black_box;

const EDGES: &[u32] = &[
    0,
    1,
    2,
    3,
    7,
    42,
    32767,
    32768,
    65535,
    65536,
    0x00ff_ffff,
    0x0100_0000,
    0x0100_0001,
    0x0100_0002,
    0x7fff_ff00,
    0x7fff_fffe,
    0x7fff_ffff,
    0x8000_0000,
    0x8000_0001,
    0x8000_007f,
    0xfeff_ffff,
    0xff00_0000,
    0xff00_0001,
    0xffff_ffd6,
    0xffff_fff9,
    0xffff_fffd,
    0xffff_fffe,
    0xffff_ffff,
];

const fn product(src0: u16, src1: u8) -> u32 {
    host_float_tests::vop2(0x07, 0, src1, src0)
}

fn programs() -> Vec<(&'static str, Vec<u32>)> {
    let left = |signed| vop1(if signed { 5 } else { 6 }, 3, 257);
    let right = |signed| vop1(if signed { 5 } else { 6 }, 4, 258);
    let pair = |a, b| vec![left(a), right(b), product(259, 4)];
    vec![
        ("ss", pair(true, true)),
        ("su", pair(true, false)),
        ("us", pair(false, true)),
        ("uu", pair(false, false)),
        ("s-raw", vec![left(true), product(259, 2)]),
        ("raw-s", vec![right(true), product(257, 4)]),
        ("u-raw", vec![left(false), product(259, 2)]),
        ("raw-u", vec![right(false), product(257, 4)]),
        ("raw", vec![product(257, 2)]),
        ("negative", vec![product(245, 2)]),
        ("positive", vec![product(244, 2)]),
        ("s-negative", vec![left(true), product(245, 3)]),
    ]
}

fn profile(nvidia: bool, max_wave: u32) {
    lower::set_host_amd(!nvidia);
    lower::set_host_nvidia(nvidia);
    lower::set_host_max_wave(max_wave);
}

fn emit(body: &[u32], bits: u32) -> HostShader {
    host_float_tests::with_float_bits(bits, || build_valu_cs(body))
}

fn converted(input: u32, signed: bool) -> f32 {
    if signed {
        input as i32 as f32
    } else {
        input as f32
    }
}

#[test]
#[ignore = "requires one physical SM 6.6 D3D12 device"]
fn integer_products() {
    let _lock = super::super::super::host::GPU_TEST_LOCK
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    let host = device(false).expect("a physical D3D12 device is required");
    // SAFETY: the LUID and options refer to the same device as the dispatch.
    let (desc, wave) = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(Default::default()).unwrap();
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .unwrap();
        let mut opts = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut opts).cast(),
                std::mem::size_of_val(&opts) as u32,
            )
            .unwrap();
        (adapter.GetDesc1().unwrap(), opts.WaveLaneCountMax)
    };
    assert!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 == 0);
    assert!(matches!(desc.VendorId, 0x1002 | 0x10de));
    profile(desc.VendorId == 0x10de, wave);
    println!("ADAPTER {:04x}:{:04x} {wave}", desc.VendorId, desc.DeviceId);
    let cases: Vec<_> = EDGES
        .iter()
        .flat_map(|&a| EDGES.iter().map(move |&b| [a, b, 0, 0]))
        .collect();
    let mut errors = 0;
    let mut total = 0;
    for (name, body) in programs().into_iter().take(4) {
        let sign = name.as_bytes();
        for bits in [0, 2, 7] {
            let shader = emit(&body, bits);
            let got = run(&host, &shader, &cases, None).expect("physical readback");
            assert_eq!(got.len(), cases.len());
            let mut neg_zero = 0;
            let mut other = 0;
            for (&[a, b, ..], result) in cases.iter().zip(got) {
                let lhs = converted(a, sign[0] == b's');
                let rhs = converted(b, sign[1] == b's');
                let want = if a == 0 || b == 0 {
                    0
                } else {
                    (lhs * rhs).to_bits()
                };
                if result != want {
                    if want == 0 && result == 0x8000_0000 {
                        neg_zero += 1;
                    } else {
                        if other == 0 {
                            println!("DIFF {name} {bits} {a:08x} {b:08x} {result:08x} {want:08x}");
                        }
                        other += 1;
                    }
                }
            }
            total += cases.len();
            errors += neg_zero + other;
            println!("READBACK {name} {bits} {} {neg_zero} {other}", cases.len());
        }
    }
    println!("RESULT {total} {errors}");
    assert_eq!(total, 12 * EDGES.len() * EDGES.len());
    assert_eq!(errors, 0);
}

#[test]
#[ignore = "run once per arm in a dedicated process"]
fn translation() {
    let programs = programs();
    let dump = std::env::var_os("LARP_TEST_EXPORT").map(std::path::PathBuf::from);
    for (label, nvidia, wave) in [("amd", false, 64), ("nvidia", true, 32)] {
        profile(nvidia, wave);
        let round = |record| {
            let mut size = 0;
            for (name, code) in &programs {
                for bits in [0, 2, 7] {
                    let s = black_box(emit(black_box(code), bits));
                    size += s.dxil.len();
                    if record && let Some(path) = &dump {
                        let file = path.join(format!("{label}-{name}-{bits}.dxil"));
                        std::fs::write(file, &s.dxil).expect("write authored example");
                    }
                }
            }
            size
        };
        let one = round(true);
        if dump.is_some() {
            continue;
        }
        for _ in 0..4 {
            assert_eq!(one, round(false));
        }
        let repeats = 64;
        let start = std::time::Instant::now();
        let mut size = 0;
        for _ in 0..repeats {
            size += round(false);
        }
        let elapsed = start.elapsed().as_nanos();
        assert_eq!(size, repeats * one);
        println!(
            "BENCH {label} {} {elapsed} {size}",
            repeats * 3 * programs.len()
        );
    }
}
