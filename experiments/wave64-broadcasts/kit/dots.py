#!/usr/bin/env python3
"""The dot-product accumulator and the four byte products have independent provenance."""

import sys
from math import prod
from fixtures import wrap, generate, W

ROOTS = (
    (0x80FF7F01, 0x80FF7F01, 0xFFFFFFF0, 0),
    (0x80808080, 0x7F7F7F7F, 0x80000000, 0),
    (0x12F3C47A, 0xE5D60B91, 0xFFFFFE00, 0),
    (0x80808080, 0x80808080, 0x7FFFFFFF, 0),
)


def inputs():
    for shape in ((64, 1, 1), (16, 8, 1), (12, 8, 2), (8, 8, 16)):
        for guest, cap in ((64, 32), (64, 64), (32, 32), (32, 64)):
            for kind in ("implicit", "explicit", "replaced", "uniform", "weight"):
                for forced in (False, True):
                    body = ["v_readlane_b32 s18, v24, 1"] if forced else []
                    body += [
                        "v_mov_b32 v4, s0",
                        "v_mov_b32 v5, s1",
                        "v_add_nc_u32 v6, s2, v24",
                        "v_mov_b32 v3, v6",
                    ]
                    if kind in ("uniform", "weight"):
                        body += ["v_mov_b32 v3, s2"]
                    if kind == "weight":
                        body += ["v_xor_b32 v4, v24, v4"]
                    if kind == "replaced":
                        body += ["v_mov_b32 v6, s2"]
                    if kind in ("explicit", "replaced"):
                        body += ["v_dot4_i32_i8 v3, v4, v5, v6"]
                    else:
                        body += ["v_dot4c_i32_i8 v3, v4, v5"]
                    body += ["v_readfirstlane_b32 s12, v3", "v_mov_b32 v3, s12"]
                    if forced:
                        body += ["v_add_nc_u32 v3, s18, v3"]
                    yield (
                        ("forced-" if forced else "free-") + kind,
                        guest,
                        cap,
                        shape,
                        wrap(shape, body),
                        ROOTS,
                        32,
                    )


def reference(label, dims, guest, root):
    forced, kind = label.split("-")

    def bytes4(x):
        return [int.from_bytes(bytes([b]), "little", signed=True) for b in x.to_bytes(4, "little")]

    def compute(leader):
        a, b, c, _ = root
        if kind == "weight":
            a ^= leader
        if kind in ("implicit", "explicit"):
            c += leader
        dot = sum(i * j for i, j in zip(bytes4(a), bytes4(b), strict=True))
        return (dot + c + (leader + 1 if forced == "forced" else 0)) & W

    return [compute(x - x % guest) for x in range(prod(dims))]


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
