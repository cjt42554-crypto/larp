// SPDX-License-Identifier: GPL-3.0-or-later
//! Opt-in production conversion path on the adapter actually used by D3D12.

use super::*;
use std::fmt::Write as _;
use std::path::PathBuf;

#[derive(Clone, Copy)]
struct Input {
    label: &'static str,
    value: u32,
    toward_zero: u16,
    nearest_even: u16,
}

impl Input {
    const fn new(label: &'static str, value: u32, toward_zero: u16, nearest_even: u16) -> Self {
        Self { label, value, toward_zero, nearest_even }
    }
}

// These exact binary32 values are spaced at quarters of one binary16 ULP from 1.
// The excess above the greatest lower binary16 value selects the rounding result.
const INPUTS: &[Input] = &[
    Input::new("exact-0", 0x3f80_0000, 0x3c00, 0x3c00),
    Input::new("below-midpoint-0", 0x3f80_0800, 0x3c00, 0x3c00),
    Input::new("midpoint-even-lower", 0x3f80_1000, 0x3c00, 0x3c00),
    Input::new("above-midpoint-0", 0x3f80_1800, 0x3c00, 0x3c01),
    Input::new("exact-1", 0x3f80_2000, 0x3c01, 0x3c01),
    Input::new("below-midpoint-1", 0x3f80_2800, 0x3c01, 0x3c01),
    Input::new("midpoint-even-upper", 0x3f80_3000, 0x3c01, 0x3c02),
    Input::new("above-midpoint-1", 0x3f80_3800, 0x3c01, 0x3c02),
    Input::new("exact-2", 0x3f80_4000, 0x3c02, 0x3c02),
    Input::new("half-subnormal-midpoint", 0x33c0_0000, 0x0001, 0x0002),
    Input::new("finite-overflow", 0x4788_b800, 0x7bff, 0x7c00),
];

const PATHS: [&str; 3] = ["packed", "mode-rtz", "mode-rne"];
const EXTRA_INPUTS: &[Input] = include!("rtz_extra_cases.rs");

fn path(name: &str) -> PathBuf {
    PathBuf::from(std::env::var_os(name).unwrap_or_else(|| panic!("missing {name}")))
}

fn open_device() -> (Host, bool) {
    let host = device(false).expect("SM 6.6 hardware device");
    // SAFETY: The reported adapter LUID belongs to this valid live device.
    let desc = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        adapter.GetDesc1().unwrap()
    };
    let pci = format!("{:04x}:{:04x}", desc.VendorId, desc.DeviceId);
    assert_eq!(pci, std::env::var("RTZ_PROBE_PCI").unwrap());
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    let nvidia = desc.VendorId == 0x10de;
    // The same setup step as larp-gpu's Host code. Never set the test override.
    crate::emit::set_host_nvidia(nvidia);
    assert_eq!(crate::emit::host_nvidia(), nvidia);
    let requested = std::env::var("LARP_F16_RTZ_NATIVE").ok();
    assert!(requested.is_none() || requested.as_deref() == Some("1"));
    let active = lower::f16_rtz_native();
    assert_eq!(active, nvidia && requested.is_some());
    println!("adapter={pci} flags={:#x} host_nvidia={nvidia} env={} active={active}", desc.Flags, requested.as_deref().unwrap_or("unset"));
    (host, active)
}

fn shader(program: &str) -> HostShader {
    let guest = path("RTZ_PROBE_GUEST");
    let code = std::fs::read(guest.join(format!("{program}.gcn"))).unwrap();
    assert_eq!(code.len() % 4, 0);
    let body = code.chunks_exact(4)
        .map(|word| u32::from_le_bytes(word.try_into().unwrap())).collect::<Vec<_>>();
    build_cs_full(&body, false, [1, 1, 1], false, true, None, |_| {})
}

#[test]
#[ignore = "emits the synthetic guest conversion without a D3D12 device"]
fn rtz_production_emit() {
    let nvidia = std::env::var("RTZ_PROBE_PCI").unwrap() == "10de:2d59";
    crate::emit::set_host_nvidia(nvidia);
    let base = path("RTZ_PROBE_OUTPUT");
    for program in PATHS {
        std::fs::write(base.join(format!("{program}.dxil")), shader(program).dxil).unwrap();
    }
}

#[test]
#[ignore = "synthetic guest conversion replay on a specified hardware D3D12 adapter"]
fn rtz_production_readback() {
    let (host, active) = open_device();
    let base = path("RTZ_PROBE_OUTPUT");
    let inputs = INPUTS.iter().chain(EXTRA_INPUTS).copied().collect::<Vec<_>>();
    let mut rows = String::from("path\tclass\tinput\tresult\trtz\trne\n");
    let mut strict_mismatch = 0;
    for program in PATHS {
        let packed = program == "packed";
        let shader = shader(program);
        std::fs::write(base.join(format!("{program}.dxil")), &shader.dxil).unwrap();
        let cases: Vec<[u32; 4]> = if packed {
            inputs.iter().map(|x| [x.value, x.value | 0x8000_0000, 0, 0]).collect()
        } else {
            inputs.iter().flat_map(|x| [x.value, x.value | 0x8000_0000]).map(|x| [x, 0, 0, 0]).collect()
        };
        let readback = run(&host, &shader, &cases, None).unwrap_or_else(|err| panic!("{program}: {err}"));
        assert_eq!(readback.len(), cases.len());
        let mut rtz_failures = 0;
        let mut rne_failures = 0;
        for (i, expected) in inputs.iter().enumerate() {
            for sign in 0..2u32 {
                let v = expected.value | (sign << 31);
                let rtz = expected.toward_zero | ((sign as u16) << 15);
                let rne = expected.nearest_even | ((sign as u16) << 15);
                let got = if packed {
                    (readback[i] >> (16 * sign)) as u16
                } else {
                    let got = readback[2 * i + sign as usize];
                    assert!(got <= 0xffff);
                    got as u16
                };
                rtz_failures += usize::from(got != rtz);
                rne_failures += usize::from(got != rne);
                writeln!(rows, "{program}\t{}\t{v:08x}\t{got:04x}\t{rtz:04x}\t{rne:04x}", expected.label).unwrap();
            }
        }
        let count = 2 * inputs.len();
        println!("{program} inputs={count} rtz_mismatches={rtz_failures} rne_mismatches={rne_failures}");
        if program == "mode-rne" {
            assert_eq!(rne_failures, 0, "the nearest-even control");
        } else if !active || std::env::var_os("RTZ_PROBE_STRICT").is_some() {
            strict_mismatch += rtz_failures;
        }
    }
    // Save the readback regardless of whether the RTZ conformance assertion fails.
    std::fs::write(base.join("readback.tsv"), rows).unwrap();
    assert_eq!(strict_mismatch, 0, "toward-zero guest conversions differ from the reference");
}
