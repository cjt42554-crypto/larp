#!/usr/bin/env python3
"""The addressed destination is chosen at dispatch, so another dword can survive."""

from fixtures import SEEDS, wrap, generate, W
from math import prod
import sys, struct


def inputs():
    seeds = [(i, *root[1:]) for i, root in enumerate(SEEDS)]
    for shape in ((64, 1, 1), (16, 8, 1), (12, 8, 2)):
        for guest, profile in ((64, 32), (64, 64), (32, 32), (32, 64)):
            for force in (False, True):
                for kind, body, read in (
                    (
                        "relative",
                        [
                            "s_mov_b32 m0, s0",
                            "v_mov_b32 v30, v24",
                            "v_mov_b32 v31, 13",
                            "v_movreld_b32 v30, v31",
                        ],
                        30,
                    ),
                    (
                        "both",
                        [
                            "s_mov_b32 m0, s0",
                            "v_mov_b32 v29, v24",
                            "v_mov_b32 v30, 13",
                            "v_mov_b32 v31, 17",
                            "v_movrelsd_b32 v29, v30",
                        ],
                        29,
                    ),
                    (
                        "source",
                        [
                            "s_mov_b32 m0, s0",
                            "v_mov_b32 v30, 13",
                            "v_mov_b32 v31, v24",
                            "v_movrels_b32 v3, v30",
                        ],
                        3,
                    ),
                    (
                        "acc",
                        ["v_cvt_f32_u32 v3, v24", "v_mov_b32 v5, 1.0", "v_fmac_f32 v3, 1.0, v5"],
                        3,
                    ),
                    ("swap", ["v_mov_b32 v3, v24", "v_mov_b32 v5, 13", "v_swap_b32 v3, v5"], 5),
                    (
                        "sdwa",
                        [
                            "v_lshlrev_b32 v3, 16, v24",
                            "v_mov_b32 v4, 13",
                            "v_mov_b32 v5, 17",
                            "v_add_nc_u32_sdwa v3, v4, v5 dst_sel:WORD_0 dst_unused:UNUSED_PRESERVE src0_sel:DWORD src1_sel:DWORD",
                        ],
                        3,
                    ),
                ):
                    before = ["v_readlane_b32 s18, v24, 1"] if force else []
                    after = [f"v_readfirstlane_b32 s12, v{read}", "v_mov_b32 v3, s12"]
                    if force:
                        after += ["v_add_nc_u32 v3, s18, v3"]
                    yield (
                        ("forced-" if force else "free-") + kind,
                        guest,
                        profile,
                        shape,
                        wrap(shape, before + body + after),
                        seeds,
                        32,
                    )


def reference(label, dims, guest, root):
    mode, kind = label.split("-")

    def lane(b):
        if kind == "acc":
            return struct.unpack("<I", struct.pack("<f", b + 1))[0]
        if kind == "swap":
            return b
        if kind == "sdwa":
            return (b << 16) | 30
        assert kind in ("relative", "both", "source")
        return b if root[0] else 13

    return [
        (lane(b) + (b + 1 if mode == "forced" else 0)) & W
        for b in range(0, prod(dims), guest)
        for _ in range(guest)
    ]


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
