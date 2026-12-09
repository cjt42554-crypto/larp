use super::*;
use crate::emit::UserData;
use std::fmt::Write;
use std::path::PathBuf;

fn dxil_shader(dxil: Vec<u8>) -> HostShader {
    HostShader {
        stage: HwStage::Cs,
        dxil,
        user_data: (0..4)
            .map(|index| UserData { index, slot: 0, root: RootType::Constants, dword: index })
            .collect(),
        static_samplers: Vec::new(),
        samplers: Vec::new(),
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
#[ignore = "requires DXC controls and native Microsoft WARP"]
fn readback_dxc_on_warp() {
    let _gpu = super::super::super::host::GPU_TEST_LOCK.lock().unwrap();
    let root = PathBuf::from(std::env::var_os("PRECISE_WARP_ROOT").expect("scratch directory"));
    let host = device(true).expect("native WARP with shader model 6.6");
    // SAFETY: the live device's LUID identifies its adapter in the DXGI factory.
    let (desc, waves) = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut waves).cast(),
                size_of_val(&waves) as u32,
            )
            .unwrap();
        (adapter.GetDesc1().unwrap(), waves)
    };
    assert_eq!((desc.VendorId, desc.DeviceId), (0x1414, 0x008c));
    assert_ne!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    println!(
        "WARP_ADAPTER {:04x}:{:04x} flags={:#x} wave_min={} wave_max={}",
        desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax,
    );

    let text = std::fs::read_to_string(root.join("inputs.tsv")).unwrap();
    let inputs: Vec<_> = text
        .lines()
        .map(|line| {
            let mut values = line.split_whitespace().map(|field| u32::from_str_radix(field, 16).unwrap());
            let [a, b, c] = std::array::from_fn(|_| values.next().expect("three operands"));
            assert!(values.next().is_none());
            [a, b, c, 0]
        })
        .collect();
    assert_eq!(inputs.len(), 131);
    let mut output = String::from("path\tcase\ta\tb\tc\tresult\n");
    for name in ["mad", "precise-mad", "precise-separate"] {
        let shader = dxil_shader(std::fs::read(root.join("dxil").join(format!("{name}.dxil"))).unwrap());
        let observed = run(&host, &shader, &inputs, None).unwrap_or_else(|err| panic!("{name}: {err}"));
        assert_eq!(observed.len(), inputs.len());
        for (i, ([a, b, c, _], bits)) in inputs.iter().zip(observed).enumerate() {
            writeln!(output, "{name}\t{i}\t{a:08x}\t{b:08x}\t{c:08x}\t{bits:08x}").unwrap();
        }
    }
    std::fs::write(root.join("readbacks.tsv"), output).unwrap();
}
