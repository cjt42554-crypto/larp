//! Exhaustive hardware check of ENCODED normalized buffer loads.
//! A standalone test module inside emit::buffer_tests::gpu.

use super::*;

#[test]
#[ignore = "Run once per physical D3D12 adapter in an isolated test process"]
fn normalized_patterns() {
    let _lock = super::super::super::host::GPU_TEST_LOCK
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    let host = device(false).expect("hardware D3D12 device required");
    // SAFETY: the LUID is from the live device used by the test. These calls
    // only retrieve the matching adapter and its description.
    let adapter = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(Default::default()).unwrap();
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .unwrap();
        adapter.GetDesc1().unwrap()
    };
    assert_eq!(adapter.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    let nv = adapter.VendorId == 0x10de;
    let previous = lower::TEST_HOST_NVIDIA.replace(Some(nv));
    println!(
        "DEVICE {:04x}:{:04x} host_nvidia={nv}",
        adapter.VendorId, adapter.DeviceId
    );
    let mut checked = 0;
    let mut failures = 0;
    for (format, bits, signed) in [
        (1u8, 8u32, false),
        (2, 8, true),
        (50, 10, false),
        (51, 10, true),
        (7, 16, false),
        (8, 16, true),
    ] {
        let shader = tbuffer_load_of_v1(0, format);
        let mut mismatches = 0;
        let mut first = None;
        let mut total = 0;
        let count = 1_u32 << bits;
        for start in (0..count).step_by(1024) {
            let cases: Vec<_> = (start..count.min(start + 1024))
                .map(|x| [x, 0, 0, 0])
                .collect();
            let got = run(&host, &shader, &cases, None).expect("run on physical adapter");
            assert_eq!(got.len(), cases.len());
            for ([a, ..], value) in cases.into_iter().zip(got) {
                // f64 represents these integer codes exactly. The quotient of
                // two such integers has an odd denominator <= 65535, leaving
                // ample separation from adjacent binary32 halfway points.
                let reference = if signed {
                    let max = (1_i32 << (bits - 1)) - 1;
                    let input = ((a << (32 - bits)) as i32) >> (32 - bits);
                    f64::from(input.max(-max)) / f64::from(max)
                } else {
                    f64::from(a) / f64::from(count - 1)
                };
                let expected = (reference as f32).to_bits();
                if value != expected {
                    mismatches += 1;
                    first.get_or_insert((a, value, expected));
                }
                total += 1;
            }
        }
        assert_eq!(total, count);
        println!(
            "FORMAT {format} {bits} {signed} {total} {mismatches} {}",
            shader.dxil.len()
        );
        if let Some((a, got, want)) = first {
            println!("FIRST_MISMATCH {format} {a} {got:08x} {want:08x}");
        }
        checked += total;
        failures += mismatches;
    }
    lower::TEST_HOST_NVIDIA.set(previous);
    println!("SUMMARY {checked} {failures}");
    assert_eq!(checked, 133632);
    assert_eq!(failures, 0);
}
