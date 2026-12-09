"""Prepare a pin-checked copy with a native WARP and DXV guard."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import tarfile

REVISIONS = {
    "baseline": "9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a",
    "candidate": "22cb6ac50603c16ccf1c6a3a67472ec33e2efe26",
}
LOWERING = {
    "baseline": "adcc8afd88cc5813fa75943157a74d32c8f61b280930b87708d141f616d25925",
    "candidate": "99059f0551911ba7fa86efd9864fe1e155fd2e676ab686f3be56889d34388236",
}
BUFFER_TESTS = "crates/larp-shader/src/emit/buffer_tests.rs"
TEST_SOURCE_SHA256 = "7c4ae6e15fa2271e39fda0c6f0c9f2429285bb3ab57d340919cb6918a1b0de7c"
ORACLE_START = "mod half_fma_reference {\n"
ORACLE_END = "#[cfg(windows)]\nmod gpu {\n"
REGRESSION_START = "    #[test]\n    fn fused_half_multiply_add_rounds_once() {\n"
REGRESSION_END = "    /// Codes of the normalized formats sampled below:"


def replace_once(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)


def between(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start)]


def instrument(source):
    source = replace_once(
        source,
        ORACLE_END,
        ORACLE_END + """
    thread_local! {
        static FP16_GUEST_WAVE64: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
    }
""",
    )
    builder = between(source, "    fn build_cs_full(", "    /// Stores `v1`")
    guarded_builder = replace_once(
        builder,
        """        if let Ok(mut v) = validator::Validator::load(validator::Validator::default_path().as_deref()) {
            let mut copy = shader.dxil.clone();
            v.validate(&mut copy).expect("DXIL validation failed");
        }
        shader
""",
        r"""        let path = std::env::var_os("LARP_DXIL").expect("set the pinned Microsoft dxil.dll");
        let mut validator = validator::Validator::load(Some(std::path::Path::new(&path)))
            .expect("load the pinned Microsoft validator");
        let mut copy = shader.dxil.clone();
        validator.validate(&mut copy).expect("Microsoft DXIL validation");
        assert_eq!(&shader.dxil[..4], b"DXBC");
        let digest = shader.dxil[4..20].iter().map(|byte| format!("{byte:02x}")).collect::<String>();
        FP16_GUEST_WAVE64.set(wave64);
        println!(
            "FP16_DXV\t{}\t{:08x}\t{:08x}\t{digest}\t{}",
            u8::from(wave64) * 32 + 32,
            body.first().copied().unwrap_or_default(),
            body.get(2).copied().unwrap_or_default(),
            shader.dxil.len(),
        );
        shader
""",
    )
    source = replace_once(source, builder, guarded_builder)
    source = replace_once(
        source,
        """    fn device(warp: bool) -> Result<Host, String> {
        let err = |e: windows::core::Error| e.message().to_string();
""",
        """    fn device(warp: bool) -> Result<Host, String> {
        assert!(warp, "choose software WARP explicitly");
        use windows_sys::Win32::System::LibraryLoader::{GetModuleHandleW, GetProcAddress};
        // SAFETY: ntdll is loaded. Only its exports are queried.
        let is_wine = unsafe {
            let module = GetModuleHandleW(windows::core::w!("ntdll.dll").as_ptr());
            assert!(!module.is_null());
            GetProcAddress(module, c"wine_get_version".as_ptr().cast()).is_some()
        };
        assert!(!is_wine, "native Windows is required");
        let err = |e: windows::core::Error| e.message().to_string();
""",
    )
    source = replace_once(
        source,
        """            Ok(Host { device })
        }
    }
""",
        r"""            let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(device.GetAdapterLuid()).map_err(err)?;
            let desc = adapter.GetDesc1().map_err(err)?;
            assert_eq!((desc.VendorId, desc.DeviceId), (0x1414, 0x008c));
            assert_ne!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
            let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
            device.CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1, (&raw mut waves).cast(), size_of_val(&waves) as u32,
            ).map_err(err)?;
            println!(
                "FP16_WARP\t{:04x}:{:04x}\t{:#x}\t{}..={}\tnative_windows=true",
                desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax,
            );
            Ok(Host { device })
        }
    }
""",
    )
    source = replace_once(
        source,
        """        let mut ran = 0;
        for (label, warp) in [("hardware", false), ("warp", true)] {
""",
        """        if std::env::var_os("FP16_WARP_ONLY_GUEST64").is_some() && !FP16_GUEST_WAVE64.get() {
            return;
        }
        let mut ran = 0;
        for (label, warp) in [("warp", true)] {
""",
    )
    return replace_once(
        source,
        """            for (case, got) in cases.iter().zip(got) {
                check(label, *case, got);
""",
        r"""            assert_eq!(got.len(), cases.len());
            for ([a, b, c, expected], got) in cases.iter().copied().zip(got) {
                println!("FP16_READBACK\t{a:08x}\t{b:08x}\t{c:08x}\t{expected:08x}\t{got:08x}");
                check(label, [a, b, c, expected], got);
""",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("role", choices=REVISIONS)
    args = parser.parse_args()
    revision = REVISIONS[args.role]
    opener = ["git", "-C", str(args.repo.resolve())]
    destination = args.destination.resolve()
    destination.mkdir()
    with subprocess.Popen([*opener, "archive", revision], stdout=subprocess.PIPE) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
            stream.extractall(destination, filter="data")
        if archive.wait():
            raise RuntimeError(f"Unable to archive {revision}")
    test_path = destination / BUFFER_TESTS
    original = test_path.read_bytes()
    production = (test_path.parent / "lower.rs").read_bytes()
    assert sha256(production).hexdigest() == LOWERING[args.role]
    frozen = subprocess.check_output([*opener, "show", f"{REVISIONS['candidate']}:{BUFFER_TESTS}"])
    assert sha256(frozen).hexdigest() == TEST_SOURCE_SHA256
    source = frozen.decode()
    oracle = between(source, ORACLE_START, ORACLE_END)
    regression = between(source, REGRESSION_START, REGRESSION_END)
    if args.role == "candidate":
        assert original == frozen
    else:
        assert original == source.replace(oracle, "").replace(regression, "").encode()
    instrumented = instrument(source)
    assert between(instrumented, ORACLE_START, ORACLE_END) == oracle
    assert between(instrumented, REGRESSION_START, REGRESSION_END) == regression
    test_path.write_bytes(instrumented.encode())
    print(f"FP16_SOURCE {args.role} {revision} LOWER_SHA256 {LOWERING[args.role]}")
    for label, fixture in (("oracle", oracle), ("regression", regression)):
        print(f"FP16_FROZEN {label} {sha256(fixture.encode()).hexdigest()}")


if __name__ == "__main__":
    main()
