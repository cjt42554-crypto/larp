"""Pack four completed captures from the recorded test directory into this package."""
import argparse
import re
from itertools import product
from pathlib import Path
import subprocess

from verify import CASES, DEVICES, REVISIONS, RESULTS, WAVES, compile_status, digest, encode_tsv, pack, restore, verify


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def compiled_info(source_root, raw_dir, repo):
    result = []
    for role, revision in REVISIONS.items():
        published = git(repo, "show", "-s", "--format=%H", revision).decode().strip()
        assert published == (raw_dir / role / "revision").read_text().strip() == revision
        tree = raw_dir / role / "source"
        path = "crates/larp-shader/src/emit/lower.rs"
        patched_harness = tree / "crates/larp-shader/src/emit/buffer_tests.rs"
        assert (tree / path).read_bytes() == git(repo, "show", f"{revision}:{path}")
        checked_fixture = tree / "crates/larp-shader/src/emit/buffer_tests/gpu/med3_dynamic_probe.rs"
        assert checked_fixture.read_bytes() == (source_root / "probe.rs").read_bytes()
        result.append((role, revision, digest((tree / path).read_bytes()), digest(patched_harness.read_bytes()),
                       digest(checked_fixture.read_bytes())))
    return result


def process_capture(raw_dir, role, device):
    capture = raw_dir / role / device
    out = RESULTS / f"{role}-{device}"
    out.mkdir()
    console = (capture / "console.log").read_text().splitlines(keepends=True)
    include = (" ... DEVICE ", "test result: ok. 1 passed", "info:  DXVK:", "info:  Found device:",
               "vkd3d_get_vk_version: vkd3d-proton - applicationVersion:")
    chosen = [line for line in console if any(marker in line for marker in include)]
    assert len(chosen) == 5 and all("/home/" not in line for line in chosen)
    (out / "console.txt").write_text("".join(chosen), encoding="utf-8")
    translation = (capture / "translation.tsv").read_bytes()
    (out / "translation.tsv").write_bytes(translation)
    status = compile_status(capture / "translation.tsv")
    signatures = []
    for (wave, shape), row in status.items():
        dxil = capture / f"{shape}-w{wave}.dxil"
        if row["translation"] == "ok":
            data = dxil.read_bytes()
            assert row["details"] == f"{len(data)} bytes"
            signatures.append((wave, shape, len(data), digest(data)))
        else:
            assert not dxil.exists()
    (out / "dxil-hashes.tsv").write_bytes(encode_tsv(("guest_wave", "shape", "bytes", "sha256"), signatures))
    raw = capture / "readback.tsv"
    raw_bytes = raw.read_bytes()
    compact = RESULTS / f"{role}-dispatches.tsv"
    data = pack(raw, status)
    if compact.exists():
        assert compact.read_bytes() == data, (role, device)
    else:
        compact.write_bytes(data)
    reconstructed, rows = restore(compact, status)
    assert reconstructed == raw_bytes
    pci, wave = DEVICES[device]
    return (role, device, REVISIONS[role], pci, wave, len(rows), raw_bytes.count(b"\n") - 1, digest(raw_bytes), digest(translation))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, help="existing med3-dynamic-probe directory")
    parser.add_argument("git_checkout", type=Path)
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    captures = args.captures.resolve()
    runs = captures / "runs"
    RESULTS.mkdir()
    revisions = compiled_info(source, runs, args.git_checkout.resolve())
    (RESULTS / "revisions.tsv").write_bytes(encode_tsv(("revision", "source_sha", "production_lower_sha256",
        "instrumented_buffer_tests_sha256", "probe_sha256"), revisions))
    programs = []
    for wave, shape in product(WAVES, CASES):
        stem = captures / "guest" / f"{shape}-w{wave}"
        programs.append((wave, shape, *(digest(stem.with_suffix(ext).read_bytes()) for ext in (".s", ".gcn", ".dxbc"))))
    (RESULTS / "guest-programs.tsv").write_bytes(encode_tsv(("guest_wave", "shape", "assembly_sha256", "text_sha256", "container_sha256"), programs))
    rows = [process_capture(runs, role, gpu) for role, gpu in product(REVISIONS, DEVICES)]
    (RESULTS / "captures.tsv").write_bytes(encode_tsv(("revision", "adapter", "source_sha", "pci", "host_wave_max", "dispatches",
        "lanes", "readback_sha256", "translation_sha256"), rows))
    verify(refresh_tables=True)


if __name__ == "__main__":
    main()
