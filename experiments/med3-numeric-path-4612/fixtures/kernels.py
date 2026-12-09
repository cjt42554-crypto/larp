"""Assemble two dynamic MED3 workloads and generate independent word expectations."""

import argparse
from pathlib import Path
import re
import struct
import subprocess

STEPS = 32
LANE_CASES = 32
SHAPES = ("throughput", "dependent")
ROOTS = {
    "finite": [0x3FA00000, 0x3FD00000, 0x3FB00000, 0x3FC00000],
    "snan": [0x3FA00000, 0x3FD00000, 0x3FB00000, 0x7F900001],
}


def masks(i):
    return (
        ((i * 0x6B89) & 0x3FFFF) | ((i & 4) << 29),
        ((i * 0x9E31) & 0x7FFFF) | ((i & 8) << 28),
        ((i * 0x4519) & 0x3FFFF) | ((i & 16) << 27),
    )


def assembly(shape, wave, ieee):
    mask = wave.bit_length() - 1
    cc = "vcc_lo" if wave == 32 else "vcc"
    code = [
        ".text",
        "v_mov_b32_e32 v7, s5",
        "s_mov_b32 s5, 0",
        "s_load_dwordx4 s[12:15], s[4:5], 0",
        "s_waitcnt lgkmcnt(0)",
        f"s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), {int(ieee)}",
        "s_nop 7",
        "v_mbcnt_lo_u32_b32 v0, -1, 0",
    ]
    if wave == 64:
        code.append("v_mbcnt_hi_u32_b32 v0, -1, v0")
    code += [
        f"v_lshlrev_b32_e32 v7, {mask}, v7",
        "v_add_nc_u32_e32 v7, v0, v7",
        "v_lshlrev_b32_e32 v8, 4, v7",
        f"v_and_b32_e32 v11, {LANE_CASES - 1}, v7",
        f"v_cmp_eq_u32_e32 {cc}, 0, v11",
        "v_mov_b32_e32 v9, s3",
        f"v_cndmask_b32_e32 v16, s2, v9, {cc}",
        "v_lshlrev_b32_e32 v11, 9, v11",
        "v_xor_b32_e32 v14, s0, v11",
        "v_lshlrev_b32_e32 v12, 1, v11",
        "v_xor_b32_e32 v15, s1, v12",
        "v_xor_b32_e32 v16, v11, v16",
    ]
    code.extend(f"v_mov_b32_e32 v{register}, 0" for register in (3, 4, 5, 6))
    for i in range(STEPS):
        a, b, c = masks(i)
        code += [
            f"v_xor_b32_e32 v9, {a:#x}, v14",
            f"v_xor_b32_e32 v10, {b:#x}, v15",
            f"v_xor_b32_e32 v11, {c:#x}, v16",
        ]
        if shape == "dependent":
            code += ["v_and_b32_e32 v17, 0xffff, v6", "v_xor_b32_e32 v10, v17, v10"]
        code += [
            "v_med3_f32 v6, v9, v10, v11",
            f"v_xor_b32_e32 v{3 + i % 3}, v6, v{3 + i % 3}",
        ]
    code += ["buffer_store_dwordx4 v[3:6], v8, s[12:15], 0 offen", "s_endpgm"]
    return "\n".join(code) + "\n"


def gcn(path, clang, wave):
    dis = subprocess.check_output([
        clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
        "-target-feature", f"+wavefrontsize{wave}", "-show-encoding", "-filetype", "asm", str(path), "-o", "-",
    ], text=True)
    path.with_suffix(".encoding.txt").write_text(dis)
    fields = re.findall(r"encoding: \[([^\]]+)\]", dis)
    assert dis.count("v_med3_f32") == STEPS
    return bytes(int(field, 16) for row in fields for field in row.split(","))


def order_key(word):
    """Order binary32 normals and infinities without performing floating arithmetic."""
    return ~word & 0xFFFFFFFF if word & 0x80000000 else word ^ 0x80000000


def expected(shape, profile, candidate_ieee, lane):
    r0, r1, regular, special = ROOTS[profile]
    lanes = lane << 9
    a_seed, b_seed = r0 ^ lanes, r1 ^ (lanes << 1)
    c_seed = (special if lane == 0 else regular) ^ lanes
    checksum = [0, 0, 0]
    last = 0
    for i in range(STEPS):
        a_mask, b_mask, c_mask = masks(i)
        a, b, c = a_seed ^ a_mask, b_seed ^ b_mask, c_seed ^ c_mask
        if shape == "dependent":
            b ^= last & 0xFFFF
        if (c & 0x7FFFFFFF) > 0x7F800000:
            assert (c & 0x7FC00000) == 0x7F800000 and lane == 0 and profile == "snan"
            # For a signaling third operand, AMD's ordered minimum quiets it.
            # The baseline's unordered numeric minimum ignores the NaN.
            last = c | 0x00400000 if candidate_ieee else min(a, b, key=order_key)
        else:
            last = sorted((a, b, c), key=order_key)[1]
        checksum[i % 3] ^= last
    return (*checksum, last)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--clang", default="clang")
    args = parser.parse_args()
    table = args.directory
    table.mkdir(exist_ok=True)
    for shape in SHAPES:
        for wave in (32, 64):
            for ieee in (True, False):
                mode = "on" if ieee else "off"
                path = table / f"{shape}-{wave}-{mode}.s"
                path.write_text(assembly(shape, wave, ieee))
                path.with_suffix(".gcn").write_bytes(gcn(path, args.clang, wave))
        for profile in ROOTS:
            (table / f"{profile}.input").write_text(" ".join(f"{v:08x}" for v in ROOTS[profile]) + "\n")
            for variant, is_candidate in (("base", False), ("candidate", True)):
                words = [expected(shape, profile, is_candidate, lane) for lane in range(LANE_CASES)]
                (table / f"{shape}-{profile}.{variant}.expected").write_text("".join(
                    " ".join(f"{v:08x}" for v in row) + "\n" for row in words
                ))


if __name__ == "__main__":
    main()
