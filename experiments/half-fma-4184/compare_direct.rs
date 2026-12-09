// SPDX-License-Identifier: GPL-3.0-or-later
// Include beside half_fma_direct_probe inside the synthetic fixture module.
// Reuse a single D3D12 device for every emitted variant and interleave bursts.
#[test]
#[ignore = "needs four emitted variants and a D3D12 hardware adapter"]
fn half_fma_interleaved_timings() {
    use std::fmt::Write;

    let _guard = super::super::super::host::GPU_TEST_LOCK.lock().unwrap();
    let host = device(false).expect("hardware D3D12 device");
    let factory: IDXGIFactory4 = unsafe { CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)) }.unwrap();
    let adapter = unsafe {
        factory.EnumAdapterByLuid::<IDXGIAdapter1>(host.device.GetAdapterLuid()).unwrap().GetDesc1()
    }.unwrap();
    let expected_vendor = std::env::var("FMA_EXPECT_VENDOR").unwrap_or_else(|_| "10de".into());
    assert_eq!(adapter.VendorId, u32::from_str_radix(&expected_vendor, 16).unwrap());
    let name_end = adapter.Description.iter().position(|&c| c == 0).unwrap_or(adapter.Description.len());
    println!("adapter={} {:04x}:{:04x}",
        String::from_utf16_lossy(&adapter.Description[..name_end]), adapter.VendorId, adapter.DeviceId);

    super::super::super::set_host_nvidia(adapter.VendorId == 0x10de);
    let inputs = std::path::PathBuf::from(std::env::var("FMA_TIMING_INPUTS").unwrap());
    let output = std::path::PathBuf::from(std::env::var("FMA_OUTPUT").unwrap());
    std::fs::create_dir_all(&output).unwrap();
    let variants = ["baseline", "compact", "parallel", "native"];
    let mut csv = String::from("round,position,shape,variant,sample,gpu_us\n");

    for independent in [false, true] {
        let shape = if independent { "independent" } else { "dependent" };
        let filename = format!("wave32-{shape}.dxil");
        let mut shader = timing_shader(false, independent);
        let programs: Vec<Vec<u8>> = variants.iter()
            .map(|variant| std::fs::read(inputs.join(variant).join(&filename)).unwrap())
            .collect();
        let readbacks: Vec<Vec<u8>> = variants.iter()
            .map(|variant| std::fs::read(inputs.join(variant).join(format!("wave32-{shape}.bin"))).unwrap())
            .collect();
        // A balanced four-treatment crossover. In each set of four rounds,
        // every variant appears in every position and follows every other once.
        // Reverse the order of the rows on the second pass.
        let order = [[0, 1, 3, 2], [1, 2, 0, 3], [2, 3, 1, 0], [3, 0, 2, 1]];
        for round in 0..8 {
            let row = if round < 4 { round } else { 7 - round };
            for (pos, &which) in order[row].iter().enumerate() {
                shader.dxil.clone_from(&programs[which]);
                let (times, words) = measure(&host, &shader);
                // The independent timing run supplies each variant's output. It is
                // also checked against CPU arithmetic separately: an FP16 backend
                // can produce different math from the correctly fused paths.
                assert!(words == readbacks[which], "unstable timing output: {shape} {}", variants[which]);
                for (sample, time) in times.iter().enumerate() {
                    writeln!(&mut csv, "{round},{pos},{shape},{},{sample},{time:.6}", variants[which]).unwrap();
                }
            }
        }
    }
    std::fs::write(output.join("bursts.csv"), csv).unwrap();
}
