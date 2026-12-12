#!/usr/bin/env python3
"""Stress dependency order, shared-slot reuse, stale destinations and lane mapping."""

from fixtures import SEEDS, wrap, generate, W
from math import prod
import re, sys


def chain(kind, n):
    code = ["v_xor_b32 v6, s0, v24"]
    for i in range(n):
        # A reversed value needs a non-arithmetic instruction. Reverse it again
        # after the scalar read so both forms implement the same recurrence.
        opaque = kind in ("opaque", "holes") or (kind == "hybrid" and i % 3 != 1)
        code.append(f"v_add_nc_u32 v3, s{(i + 1) % 4}, v6")
        if opaque:
            code.append("v_bfrev_b32 v3, v3")
        code += ["v_readfirstlane_b32 s12, v3", "v_mov_b32 v7, s12"]
        if opaque:
            code.append("v_bfrev_b32 v7, v7")
        if kind == "holes" and i + 1 < n:
            code += ["v_bfrev_b32 v10, v6", "v_readfirstlane_b32 s13, v10"]
        code += ["v_lshlrev_b32 v7, 1, v7", "v_add_nc_u32 v6, v7, v6"]
    return code + ["v_mov_b32 v3, v6"]


def fixed(guest):
    vcc = "vcc" if guest == 64 else "vcc_lo"
    finish = ["v_readfirstlane_b32 s12, v3", "v_add_nc_u32 v3, s12, v24"]
    return {
        "compare": [f"v_cmp_gt_u32 {vcc}, s2, v24", f"v_cndmask_b32 v3, 13, 29, {vcc}"] + finish,
        "compare-nested": [
            f"v_cmp_gt_u32 {vcc}, s2, v24",
            f"v_cndmask_b32 v3, 13, 29, {vcc}",
            "v_readfirstlane_b32 s14, v3",
            "v_add_nc_u32 v3, s14, v24",
        ]
        + finish,
        "uniform-chain": [
            "v_mov_b32 v3, s2",
            "v_readfirstlane_b32 s14, v3",
            "v_add_nc_u32 v3, s14, v24",
        ]
        + finish,
        "hidden-upper": [
            "v_xor_b32 v3, s0, v24",
            "v_lshlrev_b32 v3, 16, v3",
            "v_add_nc_u16 v3, 1, 1",
        ]
        + finish,
        "hidden-lower": ["v_xor_b32 v3, s0, v24", "v_add_nc_u16 v3, 1, 1 op_sel:[0,0,1]"] + finish,
        "from-x": ["v_add_nc_u32 v3, s3, v0"] + finish,
        "from-y": ["v_add_nc_u32 v3, s3, v1"] + finish,
        "from-z": ["v_add_nc_u32 v3, s3, v2"] + finish,
        "rotate": ["v_xor_b32 v3, s1, v24", "v_lshlrev_b32 v3, s2, v3", "v_xor_b32 v3, s0, v3"]
        + finish,
        "sgpr-rewrite": [
            "v_xor_b32 v3, s1, v24",
            "v_readfirstlane_b32 s12, v3",
            "v_add_nc_u32 v3, s12, v24",
            "v_readfirstlane_b32 s12, v3",
            "v_xor_b32 v3, s12, v24",
        ],
        "repeat-source": [
            "v_xor_b32 v3, s0, v24",
            "v_bfrev_b32 v3, v3",
            "v_readfirstlane_b32 s12, v3",
            "v_readfirstlane_b32 s13, v3",
            "v_mov_b32 v7, s12",
            "v_bfrev_b32 v7, v7",
            "v_mov_b32 v8, s13",
            "v_bfrev_b32 v8, v8",
            "v_add_nc_u32 v3, v7, v8",
            "v_add_nc_u32 v3, v3, v24",
        ],
        "dead-source": [
            "v_add_nc_u32 v3, s3, v24",
            "v_bfrev_b32 v3, v3",
            "v_readfirstlane_b32 s12, v3",
            "v_xor_b32 v3, s0, v24",
        ],
        "no-first": ["v_xor_b32 v3, s0, v24"],
        # A second cross-lane operation forces the legacy ordering.
        "lane-input": ["v_readlane_b32 s13, v24, 7", "v_add_nc_u32 v3, s13, v24"] + finish,
        "sgpr-use": [
            "v_xor_b32 v3, s3, v24",
            "v_readfirstlane_b32 s12, v3",
            "s_mov_b32 s13, s12",
            "v_add_nc_u32 v3, s13, v24",
        ],
    }


def inputs():
    # The non-power-of-two axes exercise wave starts in the middle of a guest row.
    for dims in (
        (64, 1, 1),
        (128, 1, 1),
        (16, 8, 1),
        (4, 8, 4),
        (12, 8, 2),
        (24, 8, 2),
        (8, 8, 16),
    ):
        for guest, cap in ((64, 32), (64, 64), (32, 64), (32, 32)):
            for name, body in fixed(guest).items():
                if name == "from-z" and dims[2] == 1:
                    continue
                if name == "from-y" and dims[1] == 1:
                    continue
                yield name, guest, cap, dims, wrap(dims, body), SEEDS, 24
    for dims in ((64, 1, 1), (128, 1, 1), (4, 8, 4), (24, 8, 2), (8, 8, 16)):
        for n in (1, 2, 3, 7, 16, 31, 64):
            for kind in ("pure", "opaque", "hybrid", "holes"):
                if n == 1 and kind in ("hybrid", "holes"):
                    continue
                yield (
                    f"{kind}-{n}",
                    64,
                    32,
                    dims,
                    wrap(dims, chain(kind, n)),
                    SEEDS,
                    16 if n <= 7 else 8,
                )


def reference(label, dims, guest, root):
    x, y, z = dims
    case = re.fullmatch("(pure|opaque|hybrid|holes)-([0-9]+)", label)
    out = []
    for base in range(0, prod(dims), guest):
        leader = (base % x, base // x % y, base // (x * y))
        pick = 29 if root[2] > base else 13
        if case:
            # All lanes add the same scalar at each step, so their initial
            # offset from the leader never changes. The leader coefficient 3
            # is odd and remains invertible even after long chains.
            start = base ^ root[0]
            end = start
            for i in range(int(case[2])):
                end = (3 * end + 2 * root[(i + 1) % 4]) & W
        for i in range(base, base + guest):
            if case:
                r = (i ^ root[0]) + end - start
            elif label == "compare":
                r = pick + i
            elif label == "compare-nested":
                r = pick + base + i
            elif label == "uniform-chain":
                r = root[2] + base + i
            elif label == "hidden-upper":
                r = (((base ^ root[0]) << 16) | 2) + i
            elif label == "hidden-lower":
                r = ((2 << 16) | ((base ^ root[0]) & 65535)) + i
            elif label.startswith("from-"):
                r = leader["xyz".index(label[-1])] + root[3] + i
            elif label == "rotate":
                r = (((base ^ root[1]) << (root[2] & 31)) ^ root[0]) + i
            elif label == "sgpr-rewrite":
                r = (((base ^ root[1]) + base) & W) ^ i
            elif label == "repeat-source":
                r = 2 * (base ^ root[0]) + i
            elif label in ("dead-source", "no-first"):
                r = i ^ root[0]
            elif label == "lane-input":
                r = 2 * base + 7 + i
            elif label == "sgpr-use":
                r = (base ^ root[3]) + i
            else:
                raise ValueError(label)
            out.append(r & W)
    assert len(out) == prod(dims)
    return out


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
