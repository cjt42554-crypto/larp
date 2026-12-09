use super::*;
use crate::emit::UserData;
use std::fmt::Write as _;
use std::path::PathBuf;

fn shader(dxil: Vec<u8>) -> HostShader {
    HostShader {
        stage: HwStage::Cs,
        dxil,
        user_data: (0..4)
            .map(|index| UserData {
                index,
                slot: 0,
                root: RootType::Constants,
                dword: index,
            })
            .collect(),
        samplers: Vec::new(),
        static_samplers: Vec::new(),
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

#[test]
#[ignore = "local DXC FP16 conformance experiment"]
fn readback_dxc_native_half() {
    let dir = PathBuf::from(std::env::var_os("F16_TEST_DIR").expect("test directory"));
    let shaders =
        PathBuf::from(std::env::var_os("F16_TEST_DXIL").expect("compiled DXIL directory"));
    let result = std::env::var_os("F16_TEST_OUTPUT").expect("readback file");
    let expected = u32::from_str_radix(
        &std::env::var("F16_TEST_VENDOR").expect("physical GPU vendor"),
        16,
    )
    .unwrap();
    let waves = std::env::var("F16_TEST_WAVES").expect("required physical wave widths");
    let host = device(false).expect("hardware D3D12 SM 6.6");
    let mut opts1 = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    let mut opts4 = D3D12_FEATURE_DATA_D3D12_OPTIONS4::default();
    // SAFETY: The queried device and DXGI adapter are live. The feature calls
    // receive the valid storage and exact size for each corresponding struct.
    let desc = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .unwrap();
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut opts1).cast(),
                size_of_val(&opts1) as u32,
            )
            .unwrap();
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS4,
                (&raw mut opts4).cast(),
                size_of_val(&opts4) as u32,
            )
            .unwrap();
        adapter.GetDesc1().unwrap()
    };
    println!(
        "ADAPTER {:04x}:{:04x} flags={:#x} native16={} wave_min={} wave_max={}",
        desc.VendorId,
        desc.DeviceId,
        desc.Flags,
        opts4.Native16BitShaderOpsSupported.as_bool(),
        opts1.WaveLaneCountMin,
        opts1.WaveLaneCountMax,
    );
    assert_eq!(desc.VendorId, expected);
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    assert!(opts1.WaveOps.as_bool());
    assert!(opts4.Native16BitShaderOpsSupported.as_bool());

    let contents = std::fs::read_to_string(dir.join("inputs.txt")).unwrap();
    let inputs: Vec<[u32; 4]> = contents
        .lines()
        .filter(|line| !line.is_empty() && !line.starts_with('#'))
        .map(|line| {
            let values: Vec<_> = line
                .split_whitespace()
                .map(|s| u32::from_str_radix(s, 16).unwrap())
                .collect();
            let [a, b, c, _, _] = values.try_into().unwrap();
            assert!(a <= 0xffff && b <= 0xffff && c <= 0xffff);
            [a, b, c, 0]
        })
        .collect();
    assert_eq!(inputs.len(), 3_305);

    let mut data = String::from("wave\tvariant\tcase\ta\tb\tc\tactual\n");
    for wave in waves.split(',').map(|w| w.parse::<u32>().unwrap()) {
        assert!((opts1.WaveLaneCountMin..=opts1.WaveLaneCountMax).contains(&wave));
        for name in ["mad", "precise-mad", "precise-separate"] {
            let dxil = shaders.join(format!("{name}-wave{wave}.dxil"));
            let observed = run(&host, &shader(std::fs::read(dxil).unwrap()), &inputs, None)
                .expect("dispatch and read back native half");
            assert_eq!(observed.len(), inputs.len());
            for (i, ([a, b, c, _], actual)) in inputs.iter().zip(observed).enumerate() {
                assert!(actual <= 0xffff, "lane {i} produced a nonbinary16 dword");
                writeln!(
                    data,
                    "{wave}\t{name}\t{i}\t{a:04x}\t{b:04x}\t{c:04x}\t{actual:04x}"
                )
                .unwrap();
            }
            println!("READ wave{wave} {name} {}", inputs.len());
        }
    }
    std::fs::write(result, data).unwrap();
}
