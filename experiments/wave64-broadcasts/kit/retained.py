#!/usr/bin/env python3
"""Reproduce retained subword reads, including an independent wave-layout requirement."""

from fixtures import SEEDS, wrap, generate
import sys


def inputs():
    for dims in ((64, 1, 1), (16, 8, 1), (4, 8, 4)):
        for guest, cap in ((64, 32), (64, 64), (32, 64), (32, 32)):
            for label, body in [
                ("add-low", ["v_lshlrev_b32 v3, 16, v24", "v_add_nc_u16 v3, 1, 1"]),
                ("add-high", ["v_mov_b32 v3, v24", "v_add_nc_u16 v3, 1, 1 op_sel:[0,0,1]"]),
                ("mul-low", ["v_lshlrev_b32 v3, 16, v24", "v_mul_lo_u16 v3, 5, 7"]),
                ("convert", ["v_lshlrev_b32 v3, 16, v24", "v_cvt_f16_f32 v3, 1.0"]),
                ("uniform", ["v_mov_b32 v3, s0", "v_add_nc_u16 v3, 1, 1"]),
                ("full", ["v_add_nc_u32 v3, s0, v24"]),
                ("plain", ["v_lshlrev_b32 v3, 16, v24", "v_add_nc_u16 v3, 1, 1"]),
            ]:
                head = ["v_readlane_b32 s18, v24, 1"]
                if label == "plain":
                    tail = ["v_add_nc_u32 v3, s1, v3"]
                else:
                    tail = ["v_readfirstlane_b32 s12, v3", "v_mov_b32 v3, s12"]
                yield (
                    label,
                    guest,
                    cap,
                    dims,
                    wrap(dims, head + body + tail + ["v_add_nc_u32 v3, s18, v3"]),
                    SEEDS,
                    48,
                )


def expected(label, lane, guest, root):
    base = lane - lane % guest
    initial = {
        "add-low": (base << 16) | 2,
        "add-high": (2 << 16) | base,
        "mul-low": (base << 16) | 35,
        "convert": (base << 16) | 0x3C00,
        "uniform": (root[0] & 0xFFFF0000) | 2,
        "full": root[0] + base,
        "plain": ((lane << 16) | 2) + root[1],
    }
    return (initial[label] + base + 1) & 0xFFFFFFFF


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
