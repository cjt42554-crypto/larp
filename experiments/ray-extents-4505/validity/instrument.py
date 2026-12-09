"""Add raw readback and optional inputs to the real upstream GPU test."""

from pathlib import Path
import sys

ROOT = Path(sys.argv[1]).resolve()
SOURCE = ROOT / "crates/larp-shader/src/emit/rayquery.rs"
text = SOURCE.read_text()
anchor = "    fn check_ray_valid_on_gpu(clamp_tmin: bool) {"
prefix, check, test_body = text.partition(anchor)
assert check == anchor and "RAY_PROBE" not in test_body


def replace_once(old, new):
    global test_body
    assert test_body.count(old) == 1, old
    test_body = test_body.replace(old, new, 1)


replace_once(
    "        let (shader, _) = build_ray_valid_shader(clamp_tmin);",
    '''        let (shader, _) = build_ray_valid_shader(clamp_tmin);
        if let Some(path) = std::env::var_os("RAY_PROBE_DXIL") {
            std::fs::write(path, &shader.dxil).expect("save DXIL for the exact GPU fixture");
        }''',
)
replace_once(
    "        let _lock = GPU_TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());",
    '''        let mut cases = cases.to_vec();
        if std::env::var_os("RAY_PROBE_MATRIX").is_some() {
            let magnitudes: [u32; 11] = [
                0, 1, 2, 0x0040_0000, 0x007f_ffff, 0x0080_0000, 0x0080_0001, 0x3f80_0000,
                0x7f80_0000, 0x7fc0_0000, 0x7f80_0001,
            ];
            let signed: Vec<_> = magnitudes
                .into_iter()
                .flat_map(|magnitude| [magnitude, magnitude | 0x8000_0000])
                .collect();
            for &min in &signed {
                for &max in &signed {
                    cases.push((
                        "bounds_matrix",
                        ray_case(f32::from_bits(min), f32::from_bits(max), [0.0; 3], [0.0, 0.0, 1.0]),
                        None,
                        ExpectTmin::Any,
                    ));
                }
            }
        }

        let _lock = GPU_TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());''',
)
replace_once(
    "            let (root, pso) = host.compute_pipeline(&shader).expect(\"compute_pipeline\");",
    '''            // SAFETY: query the live device's own DXGI adapter to identify the result.
            unsafe {
                let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0))
                    .expect("factory for adapter identity");
                let luid = host.device.GetAdapterLuid();
                let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(luid).expect("device adapter");
                let desc = adapter.GetDesc1().expect("device adapter descriptor");
                println!(
                    "RAY_ADAPTER\\t{label}\\t{:04x}\\t{:04x}\\t{:08x}\\t{:08x}:{:08x}",
                    desc.VendorId, desc.DeviceId, desc.Flags, luid.HighPart as u32, luid.LowPart,
                );
            }
            let (root, pso) = host.compute_pipeline(&shader).expect("compute_pipeline");''',
)
replace_once(
    "            for ((name, input, want_valid, want_tmin), [got_valid, got_tmin]) in cases.iter().zip(got) {",
    '''            for ((name, ud, _, _), [got_valid, got_tmin]) in cases.iter().zip(&got) {
                println!(
                    "RAY_PROBE\\t{label}\\t{name}\\t{:08x}\\t{:08x}\\t{got_valid}\\t{got_tmin:08x}",
                    ud[0], ud[1],
                );
            }
            for ((name, input, want_valid, want_tmin), [got_valid, got_tmin]) in cases.iter().zip(got) {''',
)
SOURCE.write_text(prefix + check + test_body)
