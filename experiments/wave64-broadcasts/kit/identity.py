#!/usr/bin/env python3
"""Generate straight integer DAGs. Execute the unreduced assembly one lane at a time."""

from fixtures import SEEDS, wrap, generate, W
from math import prod
from random import Random
import sys

SHAPES = ((64, 1, 1), (128, 1, 1), (12, 8, 2), (16, 16, 4))
TYPES = ("wave", "shifted", "nested", "nonlinear", "reverse", "copies", "reuse", "relay")
BOUNDARY = (0, 0xFFFFFFFF, 0x80000000, 0x7FFFFFFF)


def code(label):
    kind, trial = label.split("-")
    r = Random(0xD31A000 + int(trial))
    a = ["v_xor_b32 v6, s0, v24", "v_add_nc_u32 v9, s2, v24", "v_mul_lo_u32 v11, 13, v9"]
    for i in range(r.choice((2, 3, 6, 9, 13, 17))):
        op = r.choice(["xor_b32", "and_b32", "or_b32", "add_nc_u32", "sub_nc_u32", "mul_lo_u32"])
        x = r.choice(["s1", "s2", "s3", "v11", "v24", "v9"])
        a += [f"v_{op} v3, {x}, v6", "v_bfrev_b32 v3, v3", "v_readfirstlane_b32 s12, v3"]
        if kind == "relay":
            a += ["s_mov_b32 s13, s12", "v_mov_b32 v7, s13"]
        else:
            a += ["v_mov_b32 v7, s12"]
        if kind == "copies":
            a += ["v_mov_b32 v10, v6", "v_mov_b32 v6, v10"]
        if kind == "reuse" and i % 2 == 1:
            a += ["v_readfirstlane_b32 s14, v3", "v_add_nc_u32 v7, s14, v7"]
        a += [
            r.choice(
                [
                    "v_bfrev_b32 v7, v7",
                    "v_not_b32 v7, v7",
                    "v_xor_b32 v7, 17, v7",
                    "v_mul_lo_u32 v7, 31, v7",
                    "v_lshlrev_b32 v7, 3, v7",
                    "v_lshrrev_b32 v7, 7, v7",
                ]
            )
        ]
        a += [
            r.choice(
                ["v_add_nc_u32 v6, v6, v7", "v_add_nc_u32 v6, v7, v6", "v_sub_nc_u32 v6, v6, v7"]
            )
        ]
        if kind == "nested" and i % 2 == 0:
            a += [
                "v_xor_b32 v6, v11, v6",
                "v_readfirstlane_b32 s14, v6",
                "v_add_nc_u32 v6, s14, v9",
            ]
    if kind == "nonlinear":
        a += ["v_xor_b32 v3, v6, v24"]
    elif kind == "reverse":
        a += ["v_sub_nc_u32 v3, v7, v6"]
    elif kind == "wave":
        a += ["v_xor_b32 v3, v6, v11", "v_readfirstlane_b32 s12, v3", "v_mov_b32 v3, s12"]
    else:
        a += ["v_mov_b32 v3, v6"]
    return a


def inputs():
    for n in range(96):
        label = f"{TYPES[n % len(TYPES)]}-{n}"
        for dims in (SHAPES[(n // 8) % 4], SHAPES[(n // 8 + 1) % 4]):
            for guest, cap in ((64, 32), (64, 64) if n % 2 else (32, 32)):
                yield label, guest, cap, dims, wrap(dims, code(label)), (SEEDS[n % 2], BOUNDARY), 12


def reference(label, dims, guest, root):
    # Ordinary execution. Never replace a read by the current lane or factor a common offset.
    size = prod(dims)
    regs = {"v24": list(range(size))}
    regs.update({f"s{k}": [z] * size for k, z in enumerate(root)})

    def values(s):
        return regs[s] if s[0] in "vs" else [int(s, 0)] * size

    bops = {
        "v_add_nc_u32": lambda a, b: a + b,
        "v_sub_nc_u32": lambda a, b: a - b,
        "v_lshlrev_b32": lambda a, b: b << (a & 31),
        "v_lshrrev_b32": lambda a, b: b >> (a & 31),
        "v_mul_lo_u32": lambda a, b: a * b,
        "v_xor_b32": lambda a, b: a ^ b,
        "v_and_b32": lambda a, b: a & b,
        "v_or_b32": lambda a, b: a | b,
    }
    for ins in code(label):
        op, dst, x, *more = ins.replace(",", "").split()
        a = values(x)
        if op == "v_readfirstlane_b32":
            result = [a[i - i % guest] for i in range(size)]
        elif op in ("s_mov_b32", "v_mov_b32"):
            result = a
        elif op == "v_bfrev_b32":
            result = [int(format(i, "032b")[::-1], 2) for i in a]
        elif op == "v_not_b32":
            result = [i ^ W for i in a]
        else:
            b = values(more[0])
            fun = bops[op]
            result = [fun(i, j) & W for i, j in zip(a, b, strict=True)]
        regs[dst] = result
    return regs["v3"]


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
