// SPDX-License-Identifier: GPL-3.0-or-later
//! Repeated dispatches through the exact same translated compute pipeline.

use std::fmt::Write;
use std::path::PathBuf;

use super::*;

const SHAPES: [&str; 25] = [
    "root-echo", "untouched", "literal-off", "literal-on", "sgpr-write",
    "sgpr-read", "sgpr-both", "initial-read", "merged", "merged-both", "per-branch", "loop", "loop-both",
    "range-both", "omod-both", "exec-partial-both", "exec-empty-both", "exec-empty-unconditional-both",
    "exec-source-both", "exec-readback-both", "exec-scc-both",
    "exec-bridge-both", "exec-vector-control-both",
    "unknown-merge-both", "unrelated-read",
];
const MODE_INPUTS: [u32; 6] = [0, 1, 2, 3, 0x8000_0000, 0x8000_0001];

fn physical_device() -> Host {
    let pci = std::env::var("MED3_DYNAMIC_PCI").unwrap();
    let (vendor, device_id) = pci
        .split_once(':')
        .map(|(v, d)| (u32::from_str_radix(v, 16).unwrap(), u32::from_str_radix(d, 16).unwrap()))
        .unwrap();
    let host = device(false).expect("physical D3D12");
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    // SAFETY: Both queries use valid out references and a live D3D12 adapter LUID.
    let desc = unsafe {
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut waves).cast(),
                size_of_val(&waves) as u32,
            )
            .unwrap();
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        adapter.GetDesc1().unwrap()
    };
    assert_eq!((desc.VendorId, desc.DeviceId), (vendor, device_id));
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    assert!(waves.WaveOps.as_bool());
    println!("DEVICE {vendor:04x}:{device_id:04x} flags={:#x} wave_min={} wave_max={}",
             desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax);
    crate::emit::set_host_max_wave(waves.WaveLaneCountMax);
    crate::emit::set_host_nvidia(vendor == 0x10de);
    host
}

fn input_vectors() -> Vec<(&'static str, u32, [u32; 4])> {
    let mut inputs = Vec::new();
    const NUMERIC: [u32; 3] = [0xbf80_0000, 0x3f80_0000, 0x4000_0000];
    for (position, label) in ["first", "middle", "last"].into_iter().enumerate() {
        for nan in [0x7f81_2345, 0xff82_3456] {
            let mut words = NUMERIC;
            words[position] = nan;
            for control in MODE_INPUTS {
                inputs.push((label, nan, [words[0], words[1], words[2], control]));
            }
        }
    }
    for control in MODE_INPUTS {
        inputs.push(("finite", 0, [NUMERIC[0], NUMERIC[1], NUMERIC[2], control]));
    }
    inputs
}

#[test]
#[ignore = "synthetic compute-only repro of dispatch-varying guest IEEE"]
fn probe_dynamic_ieee() {
    let _lock = crate::emit::host::GPU_TEST_LOCK.lock().unwrap();
    let guest = PathBuf::from(std::env::var_os("MED3_DYNAMIC_GUEST").unwrap());
    let out = PathBuf::from(std::env::var_os("MED3_DYNAMIC_OUTPUT").unwrap());
    let host = if std::env::var_os("MED3_DYNAMIC_EMIT_ONLY").is_some() {
        crate::emit::set_host_max_wave(64);
        crate::emit::set_host_nvidia(false);
        None
    } else {
        Some(physical_device())
    };
    assert_eq!(crate::emit::host_float_bits(), 0);
    std::fs::create_dir_all(&out).unwrap();
    let vectors = input_vectors();
    let constants: Vec<_> = vectors.iter().map(|entry| entry.2).collect();
    let mut translated = String::from("guest_wave\tshape\ttranslation\tdetails\n");
    let mut rows = String::from("guest_wave\tshape\tposition\tnan\tsgpr_input\tsgpr_low_bit\ta\tb\tc\tlane\tword\tmode_read\n");
    for wave in [32, 64] {
        for shape in SHAPES {
            let stem = format!("{shape}-w{wave}");
            let container = std::fs::read(guest.join(format!("{stem}.dxbc"))).unwrap();
            let shader = match crate::emit::translate(&container) {
                Ok(shader) => shader,
                Err(err) => {
                    let debug = format!("{err:?}");
                    writeln!(translated, "{wave}\t{shape}\tfailed\t{debug}").unwrap();
                    assert!(matches!(err, crate::ShaderError::Unsupported { .. }), "{debug}");
                    continue;
                }
            };
            std::fs::write(out.join(format!("{stem}.dxil")), &shader.dxil).unwrap();
            writeln!(translated, "{wave}\t{shape}\tok\t{} bytes", shader.dxil.len()).unwrap();
            if let Some(host) = &host {
                let components = if shape.ends_with("-both") { 2 } else { 1 };
                let words = wave * components;
                let readback = run_full_guest_wave(host, &shader, &constants, None, words)
                    .unwrap_or_else(|err| panic!("{stem}: {err}"));
                assert_eq!(readback.len(), vectors.len() * words);
                for (&(position, nan, [a, b, c, control]), dispatch) in vectors.iter().zip(readback.chunks_exact(words)) {
                    for (lane, outputs) in dispatch.chunks_exact(components).enumerate() {
                        let word = outputs[0];
                        if shape == "root-echo" {
                            assert_eq!(word, control ^ lane as u32);
                        }
                        let ieee = control & 1;
                        let observed = outputs.get(1).map_or_else(|| "-".to_owned(), |mode| format!("{mode:08x}"));
                        writeln!(rows, "{wave}\t{shape}\t{position}\t{nan:08x}\t{control:08x}\t{ieee}\t{a:08x}\t{b:08x}\t{c:08x}\t{lane}\t{word:08x}\t{observed}").unwrap();
                    }
                }
            }
        }
    }
    std::fs::write(out.join("translation.tsv"), translated).unwrap();
    if host.is_some() {
        std::fs::write(out.join("readback.tsv"), rows).unwrap();
    }
}
