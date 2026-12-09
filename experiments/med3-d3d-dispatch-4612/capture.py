"""Repeat the translated D3D12 dispatches on one of the recorded physical adapters."""
import argparse
import os
from pathlib import Path
import subprocess

from verify import DEVICES, REVISIONS, RESULTS, compile_status, digest, table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="directory created by build.sh")
    parser.add_argument("guest", type=Path, help="directory created by generate_guest.py")
    parser.add_argument("output", type=Path, help="new directory for the captures")
    parser.add_argument("--device", choices=DEVICES, required=True)
    parser.add_argument("--wine", type=Path, required=True)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--icd", type=Path, required=True)
    parser.add_argument("--compare-original", action="store_true")
    args = parser.parse_args()
    build = args.build.resolve()
    sha = (build / "revision").read_text().strip()
    [role] = [key for key, revision in REVISIONS.items() if revision == sha]
    pinned = next(row for row in table(RESULTS / "revisions.tsv") if row["revision"] == role)
    source = build / "source/crates/larp-shader/src/emit"
    assert digest((source / "lower.rs").read_bytes()) == pinned["production_lower_sha256"]
    assert digest((source / "buffer_tests.rs").read_bytes()) == pinned["instrumented_buffer_tests_sha256"]
    assert digest((source / "buffer_tests/gpu/med3_dynamic_probe.rs").read_bytes()) == pinned["probe_sha256"]
    guest = args.guest.resolve()
    for row in table(RESULTS / "guest-programs.tsv"):
        binary = guest / f"{row['shape']}-w{row['guest_wave']}.dxbc"
        # Compare exact instruction words. The DXBC zlib bytes can vary across zlib versions.
        assert digest(binary.with_suffix(".gcn").read_bytes()) == row["text_sha256"]
    for path in (args.wine, args.icd):
        assert path.is_file(), path
    assert args.prefix.is_dir()
    output = args.output.resolve()
    output.mkdir()
    pci, host_wave = DEVICES[args.device]
    env = dict(os.environ,
               WINEPREFIX=str(args.prefix.resolve()), WINEDEBUG="-all",
               WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d",
               DXVK_CONFIG="dxgi.hideNvidiaGpu = False", VK_DRIVER_FILES=str(args.icd.resolve()),
               VKD3D_DEBUG="info", VKD3D_SHADER_CACHE="0", LARP_HOST_FLOAT="0",
               MED3_DYNAMIC_PCI=pci, MED3_DYNAMIC_GUEST="Z:" + str(guest),
               MED3_DYNAMIC_OUTPUT="Z:" + str(output))
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "LARP_SHADER_OPT", "LARP_WARP", "MED3_DYNAMIC_EMIT_ONLY"):
        env.pop(key, None)
    executable = (build / "exe.path").read_text().strip()
    proc = subprocess.run([args.wine.resolve(), executable, "probe_dynamic_ieee", "--ignored", "--nocapture",
                           "--test-threads=1"], cwd=output, env=env, capture_output=True, text=True, timeout=90)
    (output / "console.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    proc.check_returncode()
    assert f"DEVICE {pci} flags=0x0 wave_min=32 wave_max={host_wave}" in proc.stdout
    assert "1 passed; 0 failed" in proc.stdout
    translation = output / "translation.tsv"
    compile_status(translation)
    sha256 = digest((output / "readback.tsv").read_bytes())
    print(f"{role} {args.device} readback SHA-256 {sha256}")
    if args.compare_original:
        record = next(row for row in table(RESULTS / "captures.tsv")
                      if row["revision"] == role and row["adapter"] == args.device)
        assert sha256 == record["readback_sha256"]
        assert digest(translation.read_bytes()) == record["translation_sha256"]
        for row in table(RESULTS / f"{role}-{args.device}/dxil-hashes.tsv"):
            dxil = output / f"{row['shape']}-w{row['guest_wave']}.dxil"
            assert digest(dxil.read_bytes()) == row["sha256"], dxil.name


if __name__ == "__main__":
    main()
