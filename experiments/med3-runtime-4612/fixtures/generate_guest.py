"""Assemble synthetic GFX10 compute programs and package them for Larp's public translator."""

import argparse
from pathlib import Path
import struct
import subprocess
import zlib


DYNAMIC = ["s_setreg_b32 hwreg(HW_REG_MODE, 9, 1), s3", "s_nop 7"]
IEEE_OFF = ["s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), 0", "s_nop 7"]
IEEE_ON = ["s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), 1", "s_nop 7"]
MED = ["v_med3_f32 v0, v1, v2, v3"]
GET = ["s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)", "v_mov_b32_e32 v0, s6"]
COND = ["s_and_b32 s7, s3, 1", "s_cbranch_scc1 ieee_on"]
MERGED = [*COND, *IEEE_OFF, "s_branch join", "ieee_on:", *IEEE_ON, "join:", *MED]
LOOP = [
    "s_and_b32 s7, s3, 1", "s_mov_b32 s6, 0", *IEEE_OFF, "loop:",
    *MED, "s_cmp_eq_u32 s6, s7", "s_cbranch_scc1 done", *IEEE_ON,
    "s_mov_b32 s6, 1", "s_branch loop", "done:",
]
CASES = {
    "root-echo": ["v_xor_b32_e32 v0, s3, v8"],
    "untouched": MED,
    "literal-off": [*IEEE_OFF, *MED],
    "literal-on": [*IEEE_ON, *MED],
    "sgpr-write": [*DYNAMIC, *MED],
    "sgpr-read": [*DYNAMIC, *GET],
    "sgpr-both": [*DYNAMIC, *MED],
    "initial-read": GET,
    "merged": MERGED,
    "merged-both": MERGED,
    "per-branch": [*COND, *IEEE_OFF, *MED, "s_branch join", "ieee_on:", *IEEE_ON, *MED, "join:"],
    "loop": LOOP,
    "loop-both": LOOP,
    "range-both": ["s_setreg_b32 hwreg(HW_REG_MODE, 8, 2), s3", "s_nop 7", *MED],
    "omod-both": [*DYNAMIC, "v_med3_f32 v0, v1, v2, v3 mul:2"],
    "exec-partial-both": MED,
    "exec-empty-both": MED,
    "exec-empty-unconditional-both": MED,
    "exec-source-both": MED,
    "exec-readback-both": MED,
    "exec-scc-both": MED,
    "exec-bridge-both": MED,
    "exec-vector-control-both": MED,
    "unknown-merge-both": [*COND, "s_branch join", "ieee_on:", *IEEE_ON, "join:", *MED],
    "unrelated-read": [*DYNAMIC, "s_getreg_b32 s6, hwreg(HW_REG_MODE, 8, 2)", "v_mov_b32_e32 v0, s6"],
}


def assembly(shape, wave):
    lane = ["v_mbcnt_lo_u32_b32 v8, -1, 0"]
    if wave == 64:
        lane.append("v_mbcnt_hi_u32_b32 v8, -1, v8")
    prefix = [
        ".text", "s_mov_b32 s5, 0", "s_load_dwordx4 s[8:11], s[4:5], 0",
        "s_waitcnt lgkmcnt(0)", "v_mov_b32_e32 v1, s0", "v_mov_b32_e32 v2, s1",
        "v_mov_b32_e32 v3, s2", *lane,
    ]
    read_mode = "s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)"
    if shape.endswith("-both"):
        readback = [] if shape == "exec-readback-both" else [read_mode]
        suffix = [
            *readback, "v_mov_b32_e32 v1, s6",
            "v_lshlrev_b32_e32 v8, 3, v8", "buffer_store_dwordx2 v[0:1], v8, s[8:11], 0 offen",
            "s_endpgm",
        ]
    else:
        suffix = ["v_lshlrev_b32_e32 v8, 2, v8", "buffer_store_dword v0, v8, s[8:11], 0 offen", "s_endpgm"]
    body = CASES[shape]
    if shape.startswith("exec-"):
        # Keep only the upper half of a wave. The two halves of a guest wave64
        # execute on different host waves on a wave32-only device.
        limit = 64 if "empty" in shape else wave // 2 - 1
        compare = f"v_cmp_lt_u32_e32 {'vcc' if wave == 64 else 'vcc_lo'}, {limit}, v8"
        if wave == 64:
            save = "s_and_saveexec_b64 s[12:13], vcc"
            restore = "s_mov_b64 exec, s[12:13]"
        else:
            save = "s_and_saveexec_b32 s12, vcc_lo"
            restore = "s_mov_b32 exec_lo, s12"
        skip = [] if "unconditional" in shape else ["s_cbranch_execz restore"]
        if shape == "exec-readback-both":
            body = [*IEEE_ON, "s_mov_b32 s6, 0", compare, save, *skip, read_mode, "restore:", restore, *MED]
        elif shape in ("exec-source-both", "exec-scc-both", "exec-bridge-both", "exec-vector-control-both"):
            body = ["s_xor_b32 s7, s3, 1", compare, save, *skip,
                    "s_and_b32 s7, s3, 1", "restore:", restore]
            if shape == "exec-bridge-both":
                body.extend(["v_mov_b32_e32 v9, s7", "v_readfirstlane_b32 s7, v9"])
            if shape in ("exec-source-both", "exec-bridge-both"):
                body.extend(["s_setreg_b32 hwreg(HW_REG_MODE, 9, 1), s7", "s_nop 7", *MED])
            else:
                if shape == "exec-scc-both":
                    body.extend(["s_bitcmp1_b32 s7, 0", "s_cbranch_scc1 ieee_on"])
                else:
                    vcc = "vcc" if wave == 64 else "vcc_lo"
                    body.extend(["v_mov_b32_e32 v9, s7", f"v_cmp_eq_u32_e32 {vcc}, 1, v9", "s_cbranch_vccnz ieee_on"])
                body.extend([*IEEE_OFF, "s_branch join", "ieee_on:", *IEEE_ON, "join:", *MED])
        else:
            body = [*IEEE_OFF, compare, save, *skip, *DYNAMIC, "restore:", restore, *MED]
    return "\n".join([*prefix, *body, *suffix]) + "\n"


def container(code, wave):
    record = 0x68
    stage = record + 0x54
    layout = stage + 0x34
    used = layout + 40
    start = used + 20
    native = bytearray(start)
    struct.pack_into("<Q", native, 0, 6)
    for slot in (0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x48):
        struct.pack_into("<Q", native, slot, 0xDEADBEEFDEADBEEF)
    struct.pack_into("<Q", native, 0x60, record)
    struct.pack_into("<QQ", native, record, start, len(code))
    struct.pack_into("<I", native, record + 0x14, (1 << 5) if wave == 32 else 0)
    struct.pack_into("<QQII", native, record + 0x28, layout, used, 2, 1)
    struct.pack_into("<I", native, record + 0x50, 9)
    struct.pack_into("<IIII", native, stage + 0x24, 5 << 1, wave, 1, 1)
    struct.pack_into("<IIIIBBH", native, layout, 0, 0, 4, 0, 0, 0, 0)
    struct.pack_into("<IIIIBBH", native, layout + 20, 3, 0, 1, 0, 4, 1, 0)
    struct.pack_into("<BBHIIIBBBB", native, used, 3, 3, 0, 0, 0, 0, 4, 4, 1, 0)
    native.extend(code)
    fssm = struct.pack("<4sIQ", b"FSSM", 0x101, len(native)) + native
    packed = zlib.compress(fssm)
    xbch = struct.pack("<4sIQQ", b"XBCH", 3, len(packed), len(fssm)) + packed
    part = struct.pack("<II4sIII", 0x50066, 0, b"DXIL", 0x106, 0, 0)
    part += struct.pack("<4sIIIII", b"XDAT", 1, 0x24, 0x0d, 48, len(xbch)) + xbch
    part = bytearray(part + bytes(-len(part) % 4))
    struct.pack_into("<I", part, 4, len(part) // 4)
    head = struct.pack("<4s16sIIII4sI", b"DXBC", bytes(16), 1, 44 + len(part), 1, 36, b"DXIL", len(part))
    return head + part


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--objcopy", default="llvm-objcopy")
    parser.add_argument("--objdump", default="llvm-objdump")
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    for wave in (32, 64):
        for shape in CASES:
            stem = args.directory / f"{shape}-w{wave}"
            stem.with_suffix(".s").write_text(assembly(shape, wave))
            obj, raw = (stem.with_suffix(ext) for ext in (".o", ".gcn"))
            subprocess.run([args.clang, "-target", "amdgcn-amd-amdhsa", "-mcpu=gfx1036",
                            "-mno-wavefrontsize64" if wave == 32 else "-mwavefrontsize64",
                            "-c", stem.with_suffix(".s"), "-o", obj], check=True)
            subprocess.run([args.objcopy, "--dump-section", f".text={raw}", obj], check=True)
            dis = subprocess.check_output([args.objdump, "-d", "--mcpu=gfx1036", obj], text=True)
            stem.with_suffix(".dis").write_text(dis)
            stem.with_suffix(".dxbc").write_bytes(container(raw.read_bytes(), wave))


if __name__ == "__main__":
    main()
