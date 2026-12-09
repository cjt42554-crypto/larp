use super::*;
use crate::emit::UserData;
use std::fmt::Write as _;
use std::path::PathBuf;

fn dxil_shader(dxil: Vec<u8>) -> HostShader {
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
#[ignore = "separate DXC conformance fixture"]
fn readback_dxc_precise_mad() {
    let root = PathBuf::from(std::env::var_os("PRECISE_MAD_ROOT").expect("test root"));
    let result = std::env::var_os("PRECISE_MAD_RESULTS").expect("readback file");
    let vendor = std::env::var("PRECISE_MAD_VENDOR").expect("expected DXGI vendor");
    let host = device(false).expect("physical D3D12 device");
    // SAFETY: valid factory and adapter calls on a live D3D12 device.
    let desc = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .unwrap();
        adapter.GetDesc1().unwrap()
    };
    assert_eq!(desc.VendorId, u32::from_str_radix(&vendor, 16).unwrap());
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    println!(
        "ADAPTER {:04x}:{:04x} flags={:#x}",
        desc.VendorId, desc.DeviceId, desc.Flags
    );

    let text = std::fs::read_to_string(root.join("inputs.tsv")).expect("original 131 triples");
    let inputs: Vec<[u32; 4]> = text
        .lines()
        .map(|line| {
            let values: Vec<_> = line
                .split_whitespace()
                .map(|s| u32::from_str_radix(s, 16).unwrap())
                .collect();
            let [a, b, c] = values.try_into().unwrap();
            [a, b, c, 0]
        })
        .collect();
    assert_eq!(inputs.len(), 131);
    let mut out = String::from("path\tcase\ta\tb\tc\tresult\n");
    for name in ["mad", "precise-mad", "precise-separate"] {
        let shader =
            dxil_shader(std::fs::read(root.join("dxil").join(format!("{name}.dxil"))).unwrap());
        let observed = run(&host, &shader, &inputs, None).expect("dispatch DXC shader");
        assert_eq!(observed.len(), inputs.len());
        for (i, ([a, b, c, _], got)) in inputs.iter().zip(observed).enumerate() {
            writeln!(out, "{name}\t{i}\t{a:08x}\t{b:08x}\t{c:08x}\t{got:08x}").unwrap();
        }
        println!("READ {name} {} outputs", inputs.len());
    }
    std::fs::write(result, out).unwrap();
}
