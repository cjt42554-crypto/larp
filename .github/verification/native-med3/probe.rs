// SPDX-License-Identifier: GPL-3.0-or-later
//! Read three IEEE settings through the production translator and native WARP.

use std::collections::BTreeMap;
use std::fmt::Write;
use std::path::PathBuf;

use super::*;

fn read_u32(s: &str) -> u32 {
    u32::from_str_radix(s, 16).unwrap()
}

fn native_warp() -> Host {
    use windows_sys::Win32::System::LibraryLoader::{GetModuleHandleW, GetProcAddress};
    // SAFETY: ntdll is loaded in the current process, and the symbol is queried only.
    let running_on_wine = unsafe {
        let module = GetModuleHandleW(windows::core::w!("ntdll.dll").as_ptr());
        assert!(!module.is_null());
        GetProcAddress(module, c"wine_get_version".as_ptr().cast()).is_some()
    };
    assert!(!running_on_wine, "native Windows is required");
    let host = device(true).expect("Microsoft WARP D3D12");
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    // SAFETY: Both queries use valid out pointers and the live D3D12 device.
    let desc = unsafe {
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut waves).cast(),
                size_of_val(&waves) as u32,
            )
            .unwrap();
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .unwrap();
        adapter.GetDesc1().unwrap()
    };
    assert_eq!((desc.VendorId, desc.DeviceId), (0x1414, 0x008c));
    assert_ne!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    println!(
        "MED3_ADAPTER {:04x}:{:04x} flags={:#x} wave_min={} wave_max={} native_windows=true",
        desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax
    );
    crate::emit::set_host_max_wave(waves.WaveLaneCountMax);
    host
}

#[test]
#[ignore = "native Windows WARP comparison for guest IEEE-mode MED3 lowering"]
fn probe_med3_modes() {
    let _lock = crate::emit::host::GPU_TEST_LOCK.lock().unwrap();
    let root = PathBuf::from(std::env::var_os("MED3_PROBE_DIR").unwrap());
    let output = root.join(std::env::var_os("MED3_PROBE_OUTPUT").unwrap());
    std::fs::create_dir_all(&output).unwrap();
    let emit_only = std::env::var_os("MED3_COMPILE_ONLY").is_some();
    let host = if emit_only {
        crate::emit::set_host_max_wave(64);
        None
    } else {
        Some(native_warp())
    };
    crate::emit::set_host_nvidia(false);
    let expected = 0;
    assert_eq!(crate::emit::host_float_bits(), expected);
    let wave = std::env::var("MED3_PROBE_WAVE").unwrap_or_else(|_| String::from("32"));
    assert!(wave == "32" || wave == "64");
    let wave64 = wave == "64";

    let data = std::fs::read_to_string(root.join("vectors.tsv")).unwrap();
    let mut cases_by_shape = BTreeMap::<_, Vec<_>>::new();
    for line in data.lines().skip(1) {
        let [shape, label, a, b, c] = line.split('\t').collect::<Vec<_>>().try_into().unwrap();
        let args = [read_u32(a), read_u32(b), read_u32(c), 0];
        cases_by_shape.entry(shape).or_default().push((label, args));
    }
    let programs = std::fs::read_to_string(root.join("programs.tsv")).unwrap();
    if let Some(host) = &host {
        let copy = build_cs_with(&[vop1(0x001, 0, vgpr(1))], false, [1, 1, 1], wave64, true);
        let inputs: Vec<_> = cases_by_shape["dynamic"]
            .iter()
            .map(|(_, args)| *args)
            .collect();
        let observed = run(host, &copy, &inputs, None).unwrap();
        assert!(
            observed
                .iter()
                .copied()
                .eq(inputs.iter().map(|args| args[0]))
        );
    }

    let mut rows = String::from("configuration\tguest_wave\tshape\tieee\tcase\ta\tb\tc\tmed3\n");
    for row in programs.lines().skip(1) {
        let [shape, words, _] = row.split('\t').collect::<Vec<_>>().try_into().unwrap();
        let instructions: Vec<_> = words.split_whitespace().map(read_u32).collect();
        let entries = &cases_by_shape[shape];
        let inputs: Vec<_> = entries.iter().map(|(_, args)| *args).collect();
        for (setting, set) in [("untouched", None), ("off", Some(0)), ("on", Some(1))] {
            let mut code = Vec::new();
            if let Some(bit) = set {
                // s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), bit; s_nop 7
                code.extend([0xba80_0241, bit, 0xbf80_0007]);
            }
            code.extend_from_slice(&instructions);
            let shader = build_cs_with(&code, false, [1, 1, 1], wave64, true);
            let name = format!("{shape}-{setting}-guest{wave}.dxil");
            std::fs::write(output.join(name), &shader.dxil).unwrap();
            if let Some(host) = &host {
                let observed = run(host, &shader, &inputs, None).unwrap();
                assert_eq!(observed.len(), entries.len());
                for ((label, [a, b, c, _]), result) in entries.iter().zip(observed) {
                    writeln!(rows, "{expected}\t{wave}\t{shape}\t{setting}\t{label}\t{a:08x}\t{b:08x}\t{c:08x}\t{result:08x}").unwrap();
                }
            }
        }
    }
    if host.is_some() {
        std::fs::write(output.join("readback.tsv"), rows).unwrap();
    }
}
