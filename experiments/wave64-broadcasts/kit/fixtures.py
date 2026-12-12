#!/usr/bin/env python3
"""Assemble synthetic GFX1036 bodies with LLVM. No guest binary is required."""

from pathlib import Path
from hashlib import sha256
from functools import lru_cache
import csv, os, re, subprocess as sp, sys

SEEDS = (
    (0x1357000D, 0x708923ED, 0x00000011, 0xB7BBBBBB),
    (0xEACE0007, 0xF1130ABD, 0x00000021, 0x37373737),
)
W = 0xFFFFFFFF


@lru_cache(None)
def assemble(wave, program):
    cmd = [
        os.environ.get("CLANG", "clang-21"),
        "-cc1as",
        "-triple",
        "amdgcn-amd-amdhsa",
        "-target-cpu",
        "gfx1036",
        "-target-feature",
        "+wavefrontsize" + str(wave),
        "-show-encoding",
        "-filetype",
        "asm",
        "-o",
        "-",
        "-",
    ]
    result = sp.run(
        cmd, text=True, input=".text\n" + "\n".join(program) + "\n", capture_output=True
    )
    if result.returncode or result.stderr:
        raise ValueError(result.stderr)
    rows = re.findall(r"; encoding: \[([^\]]+)\]", result.stdout)
    assert len(rows) == len(program)
    data = b"".join(bytes(int(x, 16) for x in row.split(",")) for row in rows)
    assert len(data) % 4 == 0
    return tuple(int.from_bytes(data[i : i + 4], "little") for i in range(0, len(data), 4))


def header(dims):
    x, y, z = dims
    rows = ["s_mov_b32 s5, 0", "s_load_dwordx4 s[8:11], s[4:5], 0", "s_waitcnt lgkmcnt(0)"]
    if y == z == 1:
        rows += ["v_mov_b32 v24, v0"]
    else:
        rows += ["v_mov_b32 v24, v1"]
        if z > 1:
            rows += [f"v_mul_lo_u32 v25, {y}, v2", "v_add_nc_u32 v24, v25, v24"]
        rows += [f"v_mul_lo_u32 v24, {x}, v24", "v_add_nc_u32 v24, v0, v24"]
    return rows


def wrap(dims, body):
    return tuple(
        header(dims)
        + body
        + ["v_lshlrev_b32 v26, 2, v24", "buffer_store_dword v3, v26, s[8:11], 0 offen", "s_endpgm"]
    )


def hexwords(words):
    return ",".join(f"{v & W:08x}" for v in words)


def initial():
    # The initial prefix contains no other operation requesting an exact layout.
    for dims in ((64, 1, 1), (16, 8, 1)):
        for guest, cap in ((64, 32), (64, 64), (32, 64), (32, 32)):
            for label, body in [
                ("keep-hi", ["v_lshlrev_b32 v3, 16, v24", "v_add_nc_u16 v3, 1, 1"]),
                ("keep-lo", ["v_mov_b32 v3, v24", "v_add_nc_u16 v3, 1, 1 op_sel:[0,0,1]"]),
                ("all-bits", ["v_add_nc_u32 v3, s0, v24"]),
                ("uniform", ["v_mov_b32 v3, s0"]),
                (
                    "both-halves",
                    [
                        "v_lshlrev_b32 v3, 16, v24",
                        "v_add_nc_u16 v3, 1, 1",
                        "v_add_nc_u16 v3, 2, 1 op_sel:[0,0,1]",
                    ],
                ),
                ("dead", ["v_add_nc_u32 v3, s0, v24"]),
                (
                    "reread",
                    [
                        "v_add_nc_u32 v3, s0, v24",
                        "v_readfirstlane_b32 s13, v3",
                        "v_mov_b32 v3, s13",
                    ],
                ),
            ]:
                body = body + [
                    "v_readfirstlane_b32 s12, v3",
                    "v_mov_b32 v3, s12" if label != "dead" else "v_mov_b32 v3, v24",
                ]
                yield label, guest, cap, dims, wrap(dims, body), SEEDS, 48


def generate(name, items):
    folder = Path(name)
    folder.mkdir()
    ids = set()
    with (folder / "fixtures.tsv").open("x") as f, (folder / "assembly.tsv").open("x") as asm:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        a = csv.writer(asm, delimiter="\t", lineterminator="\n")
        w.writerow("id guest profile shape code seeds iterations".split())
        a.writerow("id family program".split())
        for label, guest, cap, dims, body, seeds, n in items:
            shape = "x".join(map(str, dims))
            key = f"{label}-{shape}-{guest}{cap}"
            assert key not in ids
            ids.add(key)
            words = assemble(guest, body)
            assert words[:3] == (0xBE850380, 0xF4080202, 0xFA000000), words[:3]
            w.writerow([key, guest, cap, shape, hexwords(words), "/".join(map(hexwords, seeds)), n])
            a.writerow([key, label, " | ".join(body)])
    print("Input", len(ids), "programs", sha256((folder / "fixtures.tsv").read_bytes()).hexdigest())


if __name__ == "__main__":
    generate(sys.argv[1], initial())
