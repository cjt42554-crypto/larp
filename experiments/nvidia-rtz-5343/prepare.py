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


def prepare(repo, clang):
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

    dest = HERE / "source-head"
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--clang", default="clang-21")
    args = parser.parse_args()
    prepare(args.repo.resolve(), args.clang)
