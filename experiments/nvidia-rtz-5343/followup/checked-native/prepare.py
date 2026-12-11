#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Assemble legal synthetic GFX10 bodies and insert the D3D12 readback fixture."""

import argparse
from pathlib import Path
import re
import subprocess
import tarfile


HERE = Path(__file__).resolve().parent
HEAD = "039abdc2d9134c0ef3c8f2856c4d37572ffb4377"
TESTS = Path("crates/larp-shader/src/emit/buffer_tests.rs")
LOWER = TESTS.with_name("lower.rs")
CASES = {
    "packed": ["v_cvt_pkrtz_f16_f32_e32 v0, v1, v2"],
    "mode-rtz": [
        "s_setreg_imm32_b32 hwreg(HW_REG_MODE, 2, 2), 3",
        "s_nop 7",
        "v_cvt_f16_f32_e32 v0, v1",
        "v_and_b32_e32 v0, 0xffff, v0",
    ],
    "mode-rne": [
        "s_setreg_imm32_b32 hwreg(HW_REG_MODE, 2, 2), 0",
        "s_nop 7",
        "v_cvt_f16_f32_e32 v0, v1",
        "v_and_b32_e32 v0, 0xffff, v0",
    ],
}


def assemble(clang):
    guest = HERE / "guest"
    guest.mkdir(exist_ok=True)
    for case, code in CASES.items():
        src = guest / f"{case}.s"
        src.write_text("\n".join([".text", *code, ""]))
        listing = subprocess.check_output([
            clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
            "-target-feature", "+wavefrontsize32", "-show-encoding", "-filetype", "asm", str(src), "-o", "-",
        ], text=True)
        src.with_suffix(".encoding.txt").write_text(listing)
        fields = re.findall(r"encoding: \[([^\]]+)\]", listing)
        assert len(fields) == len(code)
        src.with_suffix(".gcn").write_bytes(bytes(int(x, 16) for row in fields for x in row.split(",")))


def prepare(repo, role):
    dest = HERE / f"source-{role}"
    dest.mkdir()
    with subprocess.Popen(["git", "-C", str(repo), "archive", HEAD], stdout=subprocess.PIPE) as source:
        with tarfile.open(fileobj=source.stdout, mode="r|") as tree:
            tree.extractall(dest, filter="data")
        assert source.wait() == 0
    tests = dest / TESTS
    old = tests.read_text()
    assert old.count("mod gpu {\n") == 1
    tests.write_text(old.replace("mod gpu {\n", "mod gpu {\n    mod rtz_native_5343;\n"))
    fixture = tests.with_suffix("") / "gpu/rtz_native_5343.rs"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_bytes((HERE / "rtz_native_5343.rs").read_bytes())
    (fixture.parent / "rtz_extra_cases.rs").write_bytes((HERE / "rtz_extra_cases.rs").read_bytes())
    if role == "corrected":
        lower = dest / LOWER
        text = lower.read_text()
        start = text.index("    /// [`Self::f16_bits`] toward zero by the host's `legacyF32ToF16`")
        end = text.index("    /// `f` narrowed to an f16", start)
        helper = (HERE / "corrected-helper.rs").read_text() + "\n"
        text = text[:start] + helper + text[end:]
        original = """/// 16-bit results where MODE says toward zero) use the host's own
/// `dx.op.legacyF32ToF16` instead of ~25 integer instructions on the bits
/// (`LARP_F16_RTZ_NATIVE=1` or `on`; off by default; NVIDIA only). D3D lets
/// `f32tof16` round toward zero and NVIDIA's does; a NaN's payload is put back as the
/// bit path keeps it. One of [`crate::SWITCHES`]."""
        revised = """/// 16-bit results where MODE says toward zero) use the checked host conversion
/// (`LARP_F16_RTZ_NATIVE=1` or `on`; off by default; NVIDIA only). Its normal result
/// is corrected to the lower magnitude if needed, and exceptional values are selected
/// using the input bits. One of [`crate::SWITCHES`]."""
        assert text.count(original) == 1
        lower.write_text(text.replace(original, revised))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--clang", default="clang-21")
    args = parser.parse_args()
    assemble(args.clang)
    for variant in ("head", "corrected"):
        prepare(args.repo.resolve(), variant)
