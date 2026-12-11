#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build one synthetic workload against the integer and corrected PR emitters."""

import argparse
from hashlib import sha256
from pathlib import Path
import re
import struct
import subprocess
import tarfile


HERE = Path(__file__).resolve().parent
HEAD = "039abdc2d9134c0ef3c8f2856c4d37572ffb4377"
HELPER_SHA256 = "892c38d2fd177d4b7522feb5a35a68594cf4588f62ddf0b4cc17c98bf3c0438e"
EMIT = Path("crates/larp-shader/src/emit")
ROOTS = (0x3f800c2a, 0xbe803012, 0, 0)
STEPS = 16
LANE_CASES = 1024


def masks(step):
    lo = ((step * 0x1557b) ^ (step * step << 8)) & 0x7fffff
    hi = ((step * 0x29e377) ^ (step * step << 6)) & 0x7fffff
    return lo, hi


def normal_to_half(bits):
    exp = ((bits >> 23) & 0xff) - 127
    assert -14 <= exp <= 15
    return ((bits >> 16) & 0x8000) | ((exp + 15) << 10) | ((bits & 0x7fffff) >> 13)


def expected(lane):
    low = ROOTS[0] ^ (lane << 11)
    high = ROOTS[1] ^ (lane << 9)
    words = [0, 0, 0, 0]
    for step in range(STEPS):
        lo, hi = masks(step)
        packed = normal_to_half(low ^ lo) | (normal_to_half(high ^ hi) << 16)
        slot = step % len(words)
        words[slot] = (words[slot] + packed) & 0xffffffff
    return words


def assemble(clang):
    guest = HERE / "guest"
    guest.mkdir(exist_ok=True)
    program = [
        ".text",
        "v_mov_b32_e32 v7, s5",
        "s_mov_b32 s5, 0",
        "s_load_dwordx4 s[12:15], s[4:5], 0",
        "s_waitcnt lgkmcnt(0)",
        "v_lshlrev_b32_e32 v7, 6, v7",
        "v_add_nc_u32_e32 v7, v0, v7",
        "v_lshlrev_b32_e32 v8, 4, v7",
        "v_and_b32_e32 v9, 0x3ff, v7",
        "v_lshlrev_b32_e32 v14, 11, v9",
        "v_lshlrev_b32_e32 v15, 9, v9",
        "v_xor_b32_e32 v14, s0, v14",
        "v_xor_b32_e32 v15, s1, v15",
    ]
    program.extend(f"v_mov_b32_e32 v{register}, 0" for register in range(10, 14))
    for step in range(STEPS):
        lo, hi = masks(step)
        out = 10 + step % 4
        program += [
            f"v_xor_b32_e32 v2, {lo:#x}, v14",
            f"v_xor_b32_e32 v3, {hi:#x}, v15",
            "v_cvt_pkrtz_f16_f32_e32 v4, v2, v3",
            f"v_add_nc_u32_e32 v{out}, v4, v{out}",
        ]
    program += ["buffer_store_dwordx4 v[10:13], v8, s[12:15], 0 offen", "s_endpgm", ""]
    src = guest / "packed.s"
    src.write_text("\n".join(program))
    listing = subprocess.check_output([
        clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
        "-target-feature", "+wavefrontsize32", "-show-encoding", "-filetype", "asm", str(src), "-o", "-",
    ], text=True)
    src.with_suffix(".encoding.txt").write_text(listing)
    fields = re.findall(r"encoding: \[([^\]]+)\]", listing)
    assert listing.count("v_cvt_pkrtz_f16_f32") == STEPS
    assert len(fields) == len(program) - 2
    src.with_suffix(".gcn").write_bytes(bytes(int(x, 16) for row in fields for x in row.split(",")))
    (guest / "input.bin").write_bytes(struct.pack("<4I", *ROOTS))
    (guest / "expected.bin").write_bytes(b"".join(struct.pack("<4I", *expected(i)) for i in range(LANE_CASES)))


def prepare(repo, role, scaled_patch):
    dest = HERE / f"source-{role}"
    dest.mkdir()
    with subprocess.Popen(["git", "-C", str(repo), "archive", HEAD], stdout=subprocess.PIPE) as source:
        with tarfile.open(fileobj=source.stdout, mode="r|") as tree:
            tree.extractall(dest, filter="data")
        assert source.wait() == 0
    tests = dest / EMIT / "buffer_tests.rs"
    old = tests.read_text()
    assert old.count("mod gpu {\n") == 1
    tests.write_text(old.replace("mod gpu {\n", "mod gpu {\n    mod rtz_timing;\n"))
    fixture = tests.with_suffix("") / "gpu/rtz_timing.rs"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_bytes((HERE / "rtz_timing.rs").read_bytes())
    if role == "corrected":
        lower = dest / EMIT / "lower.rs"
        text = lower.read_text()
        beg = text.index("    /// [`Self::f16_bits`] toward zero by the host's")
        end = text.index("    /// `f` narrowed to an f16 in the low bits", beg)
        replacement = (HERE / "corrected-helper.rs").read_bytes() + b"\n"
        assert sha256(replacement).hexdigest() == HELPER_SHA256
        lower.write_text(text[:beg] + replacement.decode().rstrip() + "\n\n" + text[end:])
    if role == "scaled":
        subprocess.run(["python3", str(scaled_patch), str(dest)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--clang", default="clang-21")
    parser.add_argument("--scaled-patch", type=Path)
    args = parser.parse_args()
    assemble(args.clang)
    roles = ("integer", "corrected", "scaled") if args.scaled_patch else ("integer", "corrected")
    for role in roles:
        prepare(args.repo.resolve(), role, args.scaled_patch)
