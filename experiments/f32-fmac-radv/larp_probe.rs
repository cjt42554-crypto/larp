//! Read the production Larp translation for legal assembler-generated guest opcodes.

use std::fmt::Write;
use std::path::PathBuf;

use super::*;

fn check_device(host: &Host, expect_vendor: u32) {
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    // SAFETY: Both queries use valid buffers and the actual D3D12 device.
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
    assert_eq!(desc.VendorId, expect_vendor);
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    println!(
        "DEVICE {:04x}:{:04x} flags={:#x} wave_min={} wave_max={}",
        desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax,
    );
}

#[test]
#[ignore = "local RDNA2 arithmetic readback"]
fn probe_fmac_legacy() {
    let directory = PathBuf::from(std::env::var_os("FMAC_LARP_DIR").unwrap());
    let output = directory.join(std::env::var_os("FMAC_OUTPUT").unwrap());
    std::fs::create_dir_all(&output).unwrap();
    let expect_vendor = std::env::var("FMAC_VENDOR")
        .ok()
        .map(|x| u32::from_str_radix(&x, 16).unwrap());
    let host = expect_vendor.map(|vendor| {
        let host = device(false).expect("hardware D3D12 SM 6.6");
        check_device(&host, vendor);
        host
    });

    let words = std::fs::read(directory.join("larp-ops.bin")).unwrap();
    let [move_to_acc, legacy, ordinary, mul, add]: [u32; 5] = words
        .chunks_exact(4)
        .map(|word| u32::from_le_bytes(word.try_into().unwrap()))
        .collect::<Vec<_>>()
        .try_into()
        .unwrap();
    assert_eq!(words.len(), 20);
    let data = std::fs::read_to_string(directory.join("inputs.tsv")).unwrap();
    let inputs: Vec<_> = data
        .lines()
        .map(|line| {
            let mut values = line
                .split_whitespace()
                .map(|s| u32::from_str_radix(s, 16).unwrap());
            let args = std::array::from_fn(|i| if i == 3 { 0 } else { values.next().unwrap() });
            assert!(values.next().is_none());
            args
        })
        .collect();

    let mut rows = String::from("wave\tpath\tcase\ta\tb\tc\treadback\n");
    for wave in [32, 64] {
        for (name, body) in [
            ("legacy", [move_to_acc, legacy]),
            ("normal", [move_to_acc, ordinary]),
            ("separate", [mul, add]),
        ] {
            let shader = build_cs_with(&body, false, [1, 1, 1], wave == 64, true);
            let path = output.join(format!("{name}-guest{wave}.dxil"));
            std::fs::write(path, &shader.dxil).unwrap();

            if let Some(host) = &host {
                let observed = run(host, &shader, &inputs, None).expect("readback");
                assert_eq!(observed.len(), inputs.len());
                for (i, (&[a, b, c, _], actual)) in inputs.iter().zip(observed).enumerate() {
                    writeln!(
                        rows,
                        "{wave}\t{name}\t{i}\t{a:08x}\t{b:08x}\t{c:08x}\t{actual:08x}"
                    )
                    .unwrap();
                }
            }
        }
    }
    if host.is_some() {
        std::fs::write(output.join("larp.tsv"), rows).unwrap();
    }
}
