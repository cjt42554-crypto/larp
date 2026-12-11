#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Assemble one synthetic conversion workload and archive the exact PR head."""
import argparse
import re
import struct
import subprocess
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HEAD = "039abdc2d9134c0ef3c8f2856c4d37572ffb4377"
STEPS = 32
LANE_CASES = 1024
THREADS = 64
OPERATIONS = ("packed", "scalar")
CLASSES = {
    "common": (0x3F800000, 0xBE800000),
    "difference": (0x3F801800, 0xBE801000),
}


def masks(step):
    return ((step * 149 + 3) & 1023) << 13, ((step * 373 + 1) & 1023) << 13


def half(bits, nearest):
    exp = ((bits >> 23) & 255) - 127
    assert -14 <= exp <= 15
    frac = bits & 0x7fffff
    sign = (bits >> 16) & 0x8000
    mantissa, residue = divmod(frac, 1 << 13)
    increment = nearest and (residue > 4096 or residue == 4096 and mantissa % 2 == 1)
    return sign | (((exp + 15) << 10) + mantissa + increment)


def expected(roots, lane, nearest):
    a, b = (value ^ (lane << 13) for value in roots)
    return [
        half(a ^ lo, nearest) | (half(b ^ hi, nearest) << 16)
        for lo, hi in map(masks, range(STEPS))
    ]


def checksum(words):
    return [sum(words[i::4]) & 0xffffffff for i in range(4)]


def assemble(guest, clang, op, kind, wave):
    group_scale = THREADS.bit_length() - 1
    byte_scale = (4 * (STEPS if kind == "audit" else 4)).bit_length() - 1
    code = [
        ".text",
        # The translator sees a native lane operation and requests WaveSize.
        # v6 is unused, so the host optimizer can discard the identity swizzle.
        "ds_swizzle_b32 v6, v0 offset:0x1f",
        "s_waitcnt lgkmcnt(0)",
        "v_mov_b32_e32 v7, s5",
        "s_mov_b32 s5, 0",
        "s_load_dwordx4 s[12:15], s[4:5], 0",
        "s_waitcnt lgkmcnt(0)",
        f"v_lshlrev_b32_e32 v7, {group_scale}, v7",
        "v_add_nc_u32_e32 v7, v0, v7",
        f"v_lshlrev_b32_e32 v8, {byte_scale}, v7",
        "v_and_b32_e32 v9, 0x3ff, v7",
        "v_lshlrev_b32_e32 v14, 13, v9",
        "v_xor_b32_e32 v15, s1, v14",
        "v_xor_b32_e32 v14, s0, v14",
    ]
    if op == "scalar":
        code += ["s_setreg_imm32_b32 hwreg(HW_REG_MODE, 2, 2), 3", "s_nop 7"]
    if kind == "timing":
        code.extend(f"v_mov_b32_e32 v{i}, 0" for i in range(10, 14))
    for step in range(STEPS):
        lo, hi = masks(step)
        code += [f"v_xor_b32_e32 v2, {lo:#x}, v14", f"v_xor_b32_e32 v3, {hi:#x}, v15"]
        if op == "packed":
            code += ["v_cvt_pkrtz_f16_f32_e32 v4, v2, v3"]
        else:
            code += [
                "v_cvt_f16_f32_e32 v4, v2",
                "v_cvt_f16_f32_e32 v5, v3",
                "v_and_b32_e32 v4, 0xffff, v4",
                "v_lshlrev_b32_e32 v5, 16, v5",
                "v_or_b32_e32 v4, v5, v4",
            ]
        if kind == "audit":
            code.append(f"buffer_store_dword v4, v8, s[12:15], 0 offen offset:{4 * step}")
        else:
            dest = 10 + step % 4
            code.append(f"v_add_nc_u32_e32 v{dest}, v4, v{dest}")
    if kind == "timing":
        code.append("buffer_store_dwordx4 v[10:13], v8, s[12:15], 0 offen")
    code.append("s_endpgm")
    src = guest / f"{op}-{kind}-{wave}.s"
    src.write_text("\n".join(code) + "\n")
    listing = subprocess.check_output([
        clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
        "-target-feature", f"+wavefrontsize{wave}", "-show-encoding", "-filetype", "asm",
        src, "-o", "-",
    ], text=True)
    src.with_suffix(".encoding.txt").write_text(listing)
    fields = re.findall(r"encoding: \[([^\]]+)\]", listing)
    opcode = "v_cvt_pkrtz_f16_f32" if op == "packed" else "v_cvt_f16_f32"
    assert listing.count(opcode) == STEPS * (1 if op == "packed" else 2)
    assert len(fields) == len(code) - 1
    src.with_suffix(".gcn").write_bytes(bytes(int(x, 16) for row in fields for x in row.split(",")))


def prepare(repo, clang, work):
    dest = work / "source-head"
    if dest.exists():
        raise SystemExit(f"Use a fresh work directory. This source archive already exists at {dest}.")
    work.mkdir(parents=True, exist_ok=True)
    guest = work / "guest"
    guest.mkdir(exist_ok=True)
    for op in OPERATIONS:
        for kind in ("timing", "audit"):
            for wave in (32, 64):
                assemble(guest, clang, op, kind, wave)
    for name, roots in CLASSES.items():
        (guest / f"{name}.input").write_bytes(struct.pack("<4I", *roots, 0, 0))
        for nearest in (False, True):
            words = [expected(roots, lane, nearest) for lane in range(LANE_CASES)]
            mode = "rne" if nearest else "rtz"
            for kind, records in [("audit", words), ("timing", list(map(checksum, words)))]:
                fmt = f"<{len(records[0])}I"
                (guest / f"{name}-{mode}-{kind}.bin").write_bytes(
                    b"".join(struct.pack(fmt, *row) for row in records)
                )
    for kind in ("timing", "audit"):
        assert (guest / f"common-rne-{kind}.bin").read_bytes() == (guest / f"common-rtz-{kind}.bin").read_bytes()
        assert (guest / f"difference-rne-{kind}.bin").read_bytes() != (guest / f"difference-rtz-{kind}.bin").read_bytes()

    dest.mkdir()
    with subprocess.Popen(["git", "-C", repo, "archive", HEAD], stdout=subprocess.PIPE) as source:
        with tarfile.open(fileobj=source.stdout, mode="r|") as tree:
            tree.extractall(dest, filter="data")
        assert source.wait() == 0
    tests = dest / "crates/larp-shader/src/emit/buffer_tests.rs"
    original = tests.read_text()
    assert original.count("mod gpu {\n") == 1
    tests.write_text(original.replace("mod gpu {\n", "mod gpu {\n    mod rtz_wave;\n"))
    fixture = tests.with_suffix("") / "gpu/rtz_wave.rs"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_bytes((HERE / "rtz_wave.rs").read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--clang", default="clang-21")
    args = parser.parse_args()
    prepare(args.repo.resolve(), args.clang, args.work_dir.resolve())
