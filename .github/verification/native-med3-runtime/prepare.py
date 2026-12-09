"""Install the exact MED3 regression in a frozen checkout and select only WARP."""

import argparse
from pathlib import Path
import subprocess
import tarfile

REVISIONS = {
    "baseline": "772bd7acceac6df02cd0927355284f8d3522e6d3",
    "candidate": "7eeb875d98486c0b72f6d4e9672e6ebfa3fcf280",
}
START = "        #[test]\n        fn med3_ieee_follows_sgpr_mode_writes() {"
NEXT = "        #[test]\n        fn med3_bit2_matches_baseline_for_all_permutations_and_edge_cases() {"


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
            let _validator = validator::Validator::load(validator::Validator::default_path().as_deref())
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
                "MED3_RUNTIME_ADAPTER {:04x}:{:04x} flags={:#x} waves={}..={} native_windows=true",
                desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax,
            );
            let mut checks = 0;
""".rstrip())
    for body in ("arithmetic", "read_ieee"):
        source = replace_once(
            source,
            f"                run_cases(&build(&{body}), &inputs, |backend, input, actual| {{",
            f"""                let observed = run(&host, &build(&{body}), &inputs, None).expect("WARP readback");
                assert_eq!(observed.len(), inputs.len());
                let backend = "warp";
                for (input, actual) in inputs.iter().copied().zip(observed) {{""",
        )
    source = replace_once(
        source,
        "                    assert_eq!(\n                        actual, expected,",
        r"""                    checks += 1;
                    println!(
                        "MED3_RUNTIME_CASE\t{guest_wave}\tmed3\t{:08x}\t{:08x}\t{:08x}\t{:08x}\t{expected:08x}\t{actual:08x}",
                        input[0], input[1], input[2], input[3],
                    );
                    assert_eq!(
                        actual, expected,""",
    )
    source = replace_once(
        source,
        "                    assert_eq!(\n                        actual, input[3] & 1,",
        r"""                    checks += 1;
                    println!(
                        "MED3_RUNTIME_CASE\t{guest_wave}\tmode\t{:08x}\t{:08x}\t{:08x}\t{:08x}\t{:08x}\t{actual:08x}",
                        input[0], input[1], input[2], input[3], input[3] & 1,
                    );
                    assert_eq!(
                        actual, input[3] & 1,""",
    )
    source = replace_once(source, "                });\n                let observed", "                }\n                let observed")
    return replace_once(
        source, "                });\n            }\n        }\n",
        """                }
            }
            assert_eq!(checks, 28);
            println!("MED3_RUNTIME_CHECKS {checks}");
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
with subprocess.Popen(["git", "-C", source, "archive", revision], stdout=subprocess.PIPE) as archive:
    with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
        stream.extractall(destination, filter="data")
    if archive.wait():
        raise RuntimeError(f"unable to archive {revision}")

fixture = Path(__file__).with_name("runtime-test.rs").read_text() + "\n"
test_source = destination / "crates/larp-shader/src/emit/buffer_tests.rs"
test = test_source.read_text()
if args.role == "candidate":
    start, end = test.index(START), test.index(NEXT)
    assert test[start:end] == fixture, "the candidate in-tree test must equal the frozen fixture"
    test = test[:start] + instrument(fixture) + test[end:]
else:
    assert START not in test
    test = replace_once(test, NEXT, instrument(fixture) + NEXT)
test_source.write_text(test)
