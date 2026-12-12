#!/usr/bin/env python3
"""Probe lane masks used simultaneously as data and predicates."""

from fixtures import SEEDS, generate, wrap, W
import sys
from math import prod


def inputs():
    for shape in ((64, 1, 1), (16, 8, 1), (12, 8, 2)):
        for cap in (32, 64):
            for bit in (32, 34, 63):
                prefix = ["v_and_b32 v22, 63, v24"]
                direct = f"v_cmp_eq_u32_e32 vcc, {bit}, v22"
                aux = f"v_cmp_eq_u32_e64 s[6:7], {bit}, v22"
                other = "v_cmp_eq_u32_e32 vcc, 2, v22"
                first = ["v_readfirstlane_b32 s12, v3", "v_mov_b32 v3, s12"]
                for name, body in (
                    ("shared", [direct, "v_cndmask_b32_e32 v3, vcc_hi, v24, vcc"] + first),
                    ("separate", [aux, other, "v_cndmask_b32_e64 v3, s7, v24, vcc"] + first),
                    ("carry", [aux, other, "v_add_co_ci_u32 v3, vcc, s7, v24, vcc"] + first),
                    (
                        "dead",
                        [
                            "v_readfirstlane_b32 s12, v24",
                            direct,
                            "v_cndmask_b32_e32 v3, vcc_hi, v24, vcc",
                        ],
                    ),
                    ("no-first", [direct, "v_cndmask_b32_e32 v3, vcc_hi, v24, vcc"]),
                    ("regular", [direct, "v_cndmask_b32_e64 v3, 19, v24, vcc"] + first),
                    (
                        "pair",
                        [
                            aux,
                            "s_mov_b32 s6, 0",
                            "v_lshrrev_b64 v[2:3], 32, s[6:7]",
                            "v_add_nc_u32 v3, v2, v24",
                        ]
                        + first,
                    ),
                    ("explicit", [aux, "v_mov_b32 v3, s7", "v_add_nc_u32 v3, v3, v24"] + first),
                ):
                    yield f"{name}-{bit}", 64, cap, shape, wrap(shape, prefix + body), SEEDS[:1], 32


def reference(label, dims, guest, root):
    mode, idx = label.rsplit("-", 1)
    bit = int(idx)
    high = 1 << (bit - 32)
    out = []
    for f in range(prod(dims)):
        leader = f - f % guest
        if mode in ("shared", "separate"):
            expected = high
        elif mode in ("carry", "pair", "explicit"):
            expected = high + leader
        elif mode in ("dead", "no-first"):
            expected = f if f % guest == bit else high
        elif mode == "regular":
            expected = 19
        else:
            raise ValueError(label)
        out.append(expected & W)
    return out


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
