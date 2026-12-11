"""Install the exact MED3 regression in a frozen checkout and select only WARP."""

import argparse
from pathlib import Path
import subprocess
import tarfile

REVISIONS = {
    "baseline": "e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad",
    "candidate": "7f83343eb04597b5171f585039594162f80d3260",
}
START = "        #[test]\n        fn med3_ieee_result_classes_with_fixed_denorm_mode() {"
NEXT = {
    "baseline": "        #[test]\n        fn med3_bit2_matches_baseline_for_all_permutations_and_edge_cases() {",
    "candidate": "        #[test]\n        fn med3_ieee_follows_sgpr_mode_writes() {",
}


def replace_once(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)


def instrument(frozen):
    source = replace_once(frozen, START, START + """
            use windows_sys::Win32::System::LibraryLoader::{GetModuleHandleW, GetProcAddress};
            // SAFETY: ntdll is already loaded; this only queries its exports.
            let is_wine = unsafe {
                let module = GetModuleHandleW(windows::core::w!("ntdll.dll").as_ptr());
                assert!(!module.is_null());
                GetProcAddress(module, c"wine_get_version".as_ptr().cast()).is_some()
            };
            assert!(!is_wine, "native Windows is required");
            let _guard = crate::emit::host::GPU_TEST_LOCK.lock().unwrap();
            let mut validator = validator::Validator::load(validator::Validator::default_path().as_deref())
                .expect("official DXIL validator");
            let host = device(true).expect("native Microsoft WARP D3D12 device");
            let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
            // SAFETY: valid feature buffer and adapter queries on the live device.
            let desc = unsafe {
                host.device.CheckFeatureSupport(
                    D3D12_FEATURE_D3D12_OPTIONS1,
                    (&raw mut waves).cast(), size_of_val(&waves) as u32,
                ).unwrap();
                let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
                let warp: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
                warp.GetDesc1().unwrap()
            };
            assert_eq!((desc.VendorId, desc.DeviceId), (0x1414, 0x008c));
            assert_ne!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
            println!(
                "MED3_CLASSES_ADAPTER {:04x}:{:04x} flags={:#x} waves={}..={} native_windows=true",
                desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax,
            );
            let capture = std::path::PathBuf::from(std::env::var_os("MED3_CLASSES_DXIL").unwrap());
            let mut checks = 0;
""".rstrip())
    source = replace_once(
        source,
        "                    run_cases(&shader, &inputs, |backend, [a, b, c, expected], actual| {",
        r"""                    let mut validated = shader.dxil.clone();
                    validator.validate(&mut validated).expect("official DXIL validation");
                    let file = format!("wave{guest_wave}-ieee{ieee}.dxil");
                    std::fs::write(capture.join(file), &validated).expect("write validator output");
                    let observed = run(&host, &shader, &inputs, None).expect("WARP readback");
                    assert_eq!(observed.len(), inputs.len());
                    let backend = "warp";
                    for ([a, b, c, expected], actual) in inputs.into_iter().zip(observed) {
                        checks += 1;
                        let pass = u8::from(bits_match_nan_aware(actual, expected));
                        println!(
                            "MED3_CLASSES_CASE\t{guest_wave}\t{ieee}\t{a:08x}\t{b:08x}\t{c:08x}\t{expected:08x}\t{actual:08x}\t{pass}",
                        );""",
    )
    return replace_once(
        source, "                    });\n                }\n            }\n        }\n",
        """                    }
                }
            }
            assert_eq!(checks, 36);
            println!("MED3_CLASSES_CHECKS {checks}");
        }
""",
    )


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("source", type=Path)
parser.add_argument("destination", type=Path)
parser.add_argument("role", choices=REVISIONS)
args = parser.parse_args()
revision = REVISIONS[args.role]
source = args.source.resolve()
destination = args.destination.resolve()
destination.mkdir()
with subprocess.Popen(["git", "-C", source, "-c", "core.autocrlf=false", "archive", revision], stdout=subprocess.PIPE) as archive:
    with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
        stream.extractall(destination, filter="data")
    if archive.wait():
        raise RuntimeError(f"unable to archive {revision}")

fixture = Path(__file__).with_name("classes-test.rs").read_text()
test_source = destination / "crates/larp-shader/src/emit/buffer_tests.rs"
test = test_source.read_text()
instrumented = instrument(fixture) + "\n"
if args.role == "candidate":
    start, end = test.index(START), test.index(NEXT[args.role])
    assert test[start:end] == fixture + "\n", "the candidate in-tree test must equal the frozen fixture"
    test = test[:start] + instrumented + test[end:]
else:
    assert START not in test
    test = replace_once(test, NEXT[args.role], instrumented + NEXT[args.role])
test_source.write_text(test)
