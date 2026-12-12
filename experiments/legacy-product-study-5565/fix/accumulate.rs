
// Appended to compare.rs inside the test-only export.
#[test]
#[ignore = "a physical D3D12 adapter with a matching driver is required"]
fn accumulated_products() {
    let _lock = super::super::super::host::GPU_TEST_LOCK
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    let host = device(false).expect("physical D3D12");
    // SAFETY: the adapter is selected by the dispatch device's LUID,
    // and the options query uses a matching output pointer and size.
    let (desc, wave) = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(Default::default()).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        let mut opts = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
        host.device.CheckFeatureSupport(
            D3D12_FEATURE_D3D12_OPTIONS1,
            (&raw mut opts).cast(),
            std::mem::size_of_val(&opts) as u32,
        ).unwrap();
        (adapter.GetDesc1().unwrap(), opts.WaveLaneCountMax)
    };
    assert!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 == 0);
    assert!(matches!(desc.VendorId, 0x1002 | 0x10de));
    profile(desc.VendorId == 0x10de, wave);
    println!("ADAPTER {:04x}:{:04x} {wave}", desc.VendorId, desc.DeviceId);
    let dir = std::path::PathBuf::from(std::env::var_os("SIGN_OUTPUT").unwrap());
    let mut edges = EDGES.to_vec();
    edges.extend([4095, 4099, (-4095_i32) as u32, (-4099_i32) as u32]);
    let mut failed = 0;
    for tag in ["ss", "su", "us", "uu"] {
        let sa = tag.as_bytes()[0] == b's';
        let sb = tag.as_bytes()[1] == b's';
        let l = vop1(if sa { 5 } else { 6 }, 5, 257);
        let r = vop1(if sb { 5 } else { 6 }, 6, 258);
        let mut cases = Vec::new();
        let mut want = Vec::new();
        for &x in &edges {
            for &y in &edges {
                let a = converted(x, sa);
                let b = converted(y, sb);
                let rounded = if x == 0 || y == 0 { 0.0 } else { black_box(a * b) };
                for c in [0.0, -0.0, 1.0, -1.0, 16_785_404.0, -16_785_404.0, -rounded] {
                    cases.push([x, y, c.to_bits(), 0]);
                    want.push((rounded + c).to_bits());
                }
            }
        }
        assert_eq!(cases.len(), 7168);
        // gfx1010 encodings. v1 and v2 hold integer inputs. v3 holds the addend.
        let mac = [l, r, vop1(1, 0, 259), host_float_tests::vop2(6, 0, 6, 261)];
        let mad = [l, r, 0xd540_0000, 0x040e_0d05];
        for (op, body) in [("mac", mac), ("mad", mad)] {
            println!("PROGRAM {tag} {op} {body:08x?}");
            for bits in [0, 2, 7] {
                let shader = emit(&body, bits);
                let stem = format!("{op}-{tag}-{bits}");
                std::fs::write(dir.join(format!("{stem}.dxil")), &shader.dxil).unwrap();
                let got = run(&host, &shader, &cases, None).expect("physical readback");
                assert_eq!(got.len(), cases.len());
                let bytes: Vec<u8> = got.iter().flat_map(|v| v.to_le_bytes()).collect();
                std::fs::write(dir.join(format!("{stem}.words")), bytes).unwrap();
                let wrong = got.iter().zip(&want).filter(|(actual, expected)| actual != expected).count();
                failed += wrong;
                println!("ACCUM {op} {tag} {bits} {} {wrong}", got.len());
            }
        }
    }
    println!("ACCUMULATED {} {failed}", 24 * 7168);
    assert_eq!(failed, 0, "nonmatching accumulated results");
}
