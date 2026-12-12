#!/usr/bin/env python3
"""Scalar read-modify-write and lane bits that affect arithmetic without a select."""

from fixtures import SEEDS, wrap, generate, W
from math import prod
import sys


def inputs():
    for dims in ((64, 1, 1), (16, 8, 1), (12, 8, 2)):
        for profile in (32, 64):
            for live in ("none", "dead", "used"):
                for op in ("addk", "mulk", "constant", "root", "divide"):
                    body = ["v_and_b32 v22, 63, v24"]
                    if op in ("addk", "mulk"):
                        body += [
                            "v_cmp_eq_u32_e64 s[6:7], 34, v22",
                            "s_addk_i32 s7, 1" if op == "addk" else "s_mulk_i32 s7, 3",
                            "v_mov_b32 v3, s7",
                        ]
                    else:
                        body += ["s_and_b64 vcc, exec, " + ("s[2:3]" if op == "root" else "2")]
                        if op == "divide":
                            body += ["v_div_fmas_f32 v3, 1.0, 0, 1.0"]
                        else:
                            body += ["v_add_co_ci_u32_e32 v3, vcc, 0, v24, vcc"]
                    if live != "none":
                        body += ["v_readfirstlane_b32 s12, v24"]
                    if live == "used":
                        body += ["v_add_nc_u32 v3, s12, v3"]
                    yield f"{op}-{live}", 64, profile, dims, wrap(dims, body), SEEDS, 24


def reference(label, dims, guest, root):
    op, live = label.split("-")

    def lane(i):
        if op == "addk":
            return 5
        if op == "mulk":
            return 12
        if op == "divide":
            return 0x1F800000 if i % guest == 1 else 0x3F800000
        mask = (root[2] | root[3] << 32) if op == "root" else 2
        return i + ((mask >> (i % guest)) & 1)

    return [(lane(i) + (i - i % guest if live == "used" else 0)) & W for i in range(prod(dims))]


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
