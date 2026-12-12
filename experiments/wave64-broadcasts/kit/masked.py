#!/usr/bin/env python3
"""First reads made from scalar inputs under a nonempty EXEC branch."""

import sys, struct
from fixtures import wrap, assemble, generate
from math import prod


def bits(f):
    return struct.unpack("<I", struct.pack("<f", f))[0]


CASES = ((1.0, 1.0), (2.0, -3.0))


def inputs():
    for shape in ((64, 1, 1), (8, 8, 1), (4, 4, 4)):
        for cmp in ("eq", "le"):
            for mode, ops in [
                ("acc", ["v_fmac_f32 v3, v4, v5"]),
                ("source", ["v_add_f32 v3, v4, v3"]),
                ("double", ["v_mul_f32 v3, v3, v3"]),
                ("first", []),
                ("bits", ["v_mov_b32 v3, v3", "v_add_f32 v3, v4, v3"]),
                ("addacc", ["v_add_f32 v3, v4, v3", "v_fmac_f32 v3, v4, v5"]),
                ("guarded", ["v_add_f32 v3, v4, v3"]),
            ]:
                body = [
                    "s_mov_b32 s14, 0",
                    "s_mov_b32 s12, s3",
                    "v_mov_b32 v3, 0",
                    "v_mov_b32 v4, s0",
                    "v_mov_b32 v5, s1",
                    f"v_cmp_{cmp}_u32_e32 vcc, s2, v24",
                    "s_and_saveexec_b64 s[6:7], vcc",
                ]
                middle = [
                    "v_readlane_b32 s14, v24, 31",
                    "v_add_f32 v3, v4, v5",
                    *ops,
                    "v_readfirstlane_b32 s12, v3",
                ]
                skip = len(assemble(64, tuple(middle)))
                body += [f"s_cbranch_execz {skip}", *middle, "s_or_b64 exec, exec, s[6:7]"]
                if mode == "guarded":
                    body += ["v_xor_b32 v3, s12, v3"]
                else:
                    body += ["v_mov_b32 v3, s12"]
                body += ["v_add_nc_u32 v3, s14, v3"]
                seeds = tuple(
                    (bits(a), bits(b), n, 0x51A704D3)
                    for a, b in CASES
                    for n in (0, 1, 31, 32, 33, 63, 64)
                )
                yield f"{mode}-{cmp}", 64, 32, shape, wrap(shape, body), seeds, 16


def reference(label, dims, guest, root):
    mode, cmp = label.split("-")
    x, y, n, initial = root
    asf = lambda w: struct.unpack("<f", struct.pack("<I", w))[0]
    a, b = asf(x), asf(y)
    t = a + b
    answer = bits(
        {
            "first": t,
            "acc": t + a * b,
            "source": t + a,
            "bits": t + a,
            "double": t * t,
            "addacc": t + a + a * b,
            "guarded": t + a,
        }[mode]
    )
    live = [(i == n if cmp == "eq" else i >= n) for i in range(prod(dims))]
    out = answer if any(live) else initial
    return [
        ((out ^ (answer if active and mode == "guarded" else 0)) + (31 if any(live) else 0))
        & 0xFFFFFFFF
        for active in live
    ]


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
