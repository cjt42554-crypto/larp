// SPDX-License-Identifier: GPL-3.0-or-later
//! Production translation of an unmodified MED3 whose operands are runtime bits.

use std::fmt::Write;
use std::path::PathBuf;

use super::*;

// llvm-mc -triple=amdgcn-amd-amdhsa -mcpu=gfx1036 -show-encoding:
// v_med3_f32 v0, v1, v2, v3
const MED3: [u32; 2] = [0xd557_0000, 0x040e_0501];

#[test]
#[ignore = "compile-only witness for a guest MODE.IEEE write"]
fn emit_explicit_med3_ieee() {
    let root = PathBuf::from(std::env::var_os("MED3_PROBE_DIR").unwrap());
    let output = root.join(std::env::var_os("MED3_PROBE_OUTPUT").unwrap());
    std::fs::create_dir_all(&output).unwrap();
    crate::emit::set_host_nvidia(false);
    crate::emit::set_host_max_wave(64);
    assert_eq!(crate::emit::host_float_bits(), 0);

    for wave in [32, 64] {
        let baseline = build_cs_with(&MED3, false, [1, 1, 1], wave == 64, true);
        for ieee in [0, 1] {
            // s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), <ieee>; s_nop 7
            let body = [0xba80_0241, ieee, 0xbf80_0007, MED3[0], MED3[1]];
            let shader = build_cs_with(&body, false, [1, 1, 1], wave == 64, true);
            std::fs::write(output.join(format!("explicit{ieee}-guest{wave}.dxil")), &shader.dxil).unwrap();
            assert_eq!(shader.dxil, baseline.dxil, "guest wave{wave}, explicit IEEE={ieee}");
        }
    }
}

#[test]
#[ignore = "optional physical D3D12 comparison for the RDNA2 MED3 experiment"]
fn probe_dynamic_med3() {
    let _lock = crate::emit::host::GPU_TEST_LOCK.lock().unwrap();
    let root = PathBuf::from(std::env::var_os("MED3_PROBE_DIR").unwrap());
    let output = root.join(std::env::var_os("MED3_PROBE_OUTPUT").unwrap());
    std::fs::create_dir_all(&output).unwrap();
    let (vendor, device_id) = std::env::var("MED3_PROBE_PCI")
        .unwrap()
        .split_once(':')
        .map(|(v, d)| (u32::from_str_radix(v, 16).unwrap(), u32::from_str_radix(d, 16).unwrap()))
        .unwrap();

    let host = device(false).expect("physical D3D12 SM 6.6");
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
    assert_eq!((desc.VendorId, desc.DeviceId), (vendor, device_id));
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    println!(
        "DEVICE {:04x}:{:04x} flags={:#x} wave_min={} wave_max={}",
        desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax,
    );
    crate::emit::set_host_nvidia(vendor == 0x10de);
    crate::emit::set_host_max_wave(waves.WaveLaneCountMax);
    assert_eq!(crate::emit::host_float_bits(), 0);

    let text = std::fs::read_to_string(root.join("cases.tsv")).unwrap();
    let (labels, inputs): (Vec<_>, Vec<_>) = text
        .lines()
        .skip(1)
        .map(|line| {
            let mut fields = line.split('\t');
            let label = fields.next().unwrap();
            let mut args = [0u32; 4];
            for arg in &mut args[..3] {
                *arg = u32::from_str_radix(fields.next().unwrap(), 16).unwrap();
            }
            assert!(fields.next().is_none());
            (label, args)
        })
        .unzip();
    assert!(!inputs.is_empty());

    // The fixture moves the four root constants into v1-v4 and stores v0 raw.
    // The control checks that the fixture preserves every raw pattern, including sNaNs.
    let copy = build_cs_with(&[vop1(0x001, 0, vgpr(1))], false, [1, 1, 1], false, true);
    let copied = run(&host, &copy, &inputs, None).expect("input bit copy");
    assert!(copied.iter().copied().eq(inputs.iter().map(|args| args[0])));

    let mut rows = String::from("guest_wave\tcase\ta\tb\tc\tmed3\n");
    for wave in [32, 64] {
        let shader = build_cs_with(&MED3, false, [1, 1, 1], wave == 64, true);
        std::fs::write(output.join(format!("dynamic-med3-guest{wave}.dxil")), &shader.dxil).unwrap();
        let observed = run(&host, &shader, &inputs, None).expect("MED3 readback");
        assert_eq!(observed.len(), inputs.len());
        for ((label, [a, b, c, _]), actual) in labels.iter().zip(&inputs).zip(observed) {
            writeln!(rows, "{wave}\t{label}\t{a:08x}\t{b:08x}\t{c:08x}\t{actual:08x}").unwrap();
        }
    }
    std::fs::write(output.join("dxil.tsv"), rows).unwrap();
}
