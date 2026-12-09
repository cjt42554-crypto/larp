#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture DXIL from a few existing image-load tests in an exact scratch build."""

import argparse
import csv
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile


HERE = Path(__file__).resolve().parent
TESTS = (
    "int_image_load_emits_texture_load_i32",
    "int_image_load_mip_emits_texture_load_i32",
    "int_image_load_sparse_dmask_emits_texture_load_i32",
    "int_image_load_through_branch_phi_emits_texture_load_i32",
    "float_image_load_stays_texture_load_f32",
)


def collect(source, revision, work):
    checkout = work / "checkout"
    if not checkout.exists():
        checkout.mkdir(parents=True)
        archive = subprocess.check_output(["git", "-C", source, "archive", revision])
        with tarfile.open(fileobj=BytesIO(archive)) as tar:
            tar.extractall(checkout, filter="data")
        lower = checkout / "crates/larp-shader/src/emit/lower.rs"
        old = "        lower_image_load_cs_with(load, body).dxil\n"
        new = """        let bytes = lower_image_load_cs_with(load, body).dxil;
        if let Some(path) = std::env::var_os("F32_COST_IMAGE_CAPTURE") {
            std::fs::write(path, &bytes).expect("save image test DXIL");
        }
        bytes
"""
        code = lower.read_text(encoding="utf-8")
        assert code.count(old) == 1
        lower.write_text(code.replace(old, new), encoding="utf-8")
        (work / "revision").write_text(revision, encoding="utf-8")
    assert (work / "revision").read_text(encoding="utf-8") == revision
    env = {k: v for k, v in os.environ.items() if not k.startswith("LARP_")}
    env["CARGO_TARGET_DIR"] = str((work / "target").resolve())
    rustup = Path.home() / ".cargo/bin/cargo"
    tool_root = HERE.parent / "pipeline/code-review/tooling"
    mingw = Path(env.get("F32_COST_MINGW", str(tool_root / "mingw/usr/bin")))
    sysroot = Path(env.get("F32_COST_SYSROOT", str(HERE.parent / "fma-direct/tooling/sysroot")))
    wine = Path(env.get("F32_COST_WINE", str(Path.home() / ".local/share/gta6-test/GE-Proton11-16-x86_64/files/bin/wine")))
    env["PATH"] = f"{rustup.parent}:{mingw}:{env['PATH']}"
    env["CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"] = str(mingw / "x86_64-w64-mingw32-gcc-posix")
    env["CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS"] = f"--sysroot={sysroot} -Clink-arg=-static -Clink-arg=-luuid"
    env["CC_x86_64_pc_windows_gnu"] = str(mingw / "x86_64-w64-mingw32-gcc-posix")
    env["AR_x86_64_pc_windows_gnu"] = str(mingw / "x86_64-w64-mingw32-ar")
    env["WINEPREFIX"] = env.get("F32_COST_WINEPREFIX", str(tool_root / "prefix-hardware"))
    env["WINEDEBUG"] = "-all"
    env["VK_DRIVER_FILES"] = "/usr/share/vulkan/icd.d/lvp_icd.json"
    build = subprocess.run([rustup, "+1.99.1", "test", "--locked", "-p", "larp-shader", "--lib", "--release",
                            "--no-run", "--target", "x86_64-pc-windows-gnu", "-j", "2", "--message-format=json"],
                           cwd=checkout, env=env, text=True, stdout=subprocess.PIPE)
    (work / "build.json").write_text(build.stdout, encoding="utf-8")
    events = [json.loads(line) for line in build.stdout.splitlines()]
    if build.returncode:
        for event in events:
            if event["reason"] == "compiler-message" and event["message"]["level"] == "error":
                print(event["message"]["rendered"])
        build.check_returncode()
    (test_binary,) = [row["executable"] for row in events if row["reason"] == "compiler-artifact"
                      and row["target"]["name"] == "larp_shader" and row.get("executable")]

    prefix = "emit::lower::int_image_load_tests::"
    with (work / "suite.log").open("w", encoding="utf-8") as log:
        for test in TESTS:
            output = (work / f"{test}.dxil").resolve()
            windows_path = "Z:" + str(output).replace("/", "\\")
            result = subprocess.check_output([wine, test_binary, prefix + test, "--exact", "--test-threads=1"],
                                             env={**env, "F32_COST_IMAGE_CAPTURE": windows_path}, text=True)
            assert "1 passed" in result and output.stat().st_size > 0, result
            log.write(result)
        if revision == "0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449":
            result = subprocess.check_output([wine, test_binary, prefix + "only_guest_fused_f32_multiply_adds_get_a_precise_dxil_call",
                                              "--exact", "--test-threads=1"], env=env, text=True)
            assert "1 passed" in result, result
            log.write(result)


def compare(work, table, dxv):
    with tempfile.TemporaryDirectory() as temp, table.open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(["upstream_test", "dxil_bytes", "sha256", "base_equal_to_candidate"])
        for test in TESTS:
            old, new = [work / name / f"{test}.dxil" for name in ("base", "final")]
            raw = old.read_bytes()
            assert raw == new.read_bytes(), test
            if dxv:
                signed = Path(temp) / "signed.dxil"
                subprocess.run([dxv, f"-o={signed}", new], check=True, capture_output=True)
                assert signed.read_bytes() == raw, test
            writer.writerow([test, len(raw), hashlib.sha256(raw).hexdigest(), True])
    print(f"Confirmed {len(TESTS)} identical upstream fixture outputs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=("base", "final", "compare"))
    parser.add_argument("--source", type=Path, default=HERE.parent / "larp")
    parser.add_argument("--table", type=Path, default=HERE / "final-results/upstream-tests.tsv")
    parser.add_argument("--dxv")
    args = parser.parse_args()
    alternatives = {"base": "aad75b9e7399280b8c1227e45706cc50b20812e0",
                    "final": "0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449"}
    work = HERE / "suite"
    if args.variant == "compare":
        compare(work, args.table, args.dxv)
    else:
        collect(args.source.resolve(), alternatives[args.variant], work / args.variant)


if __name__ == "__main__":
    main()
