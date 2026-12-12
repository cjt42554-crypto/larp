#!/usr/bin/env python3
"""Cases where a blanket rewrite or a count of unrelated operations is wrong."""

import sys
from math import prod
from fixtures import SEEDS, W, wrap, generate


def programs(shape):
    # b = 3*i - 2, q = first(rev(root[0] XOR i)), x = b + q,
    # r = rev(first(rev(x))). Final x - r must be 3*(i-L).
    head = [
        "v_mul_lo_u32 v5, 3, v24",
        "v_add_nc_u32 v5, -2, v5",
        "v_xor_b32 v3, s0, v24",
        "v_bfrev_b32 v3, v3",
        "v_readfirstlane_b32 s12, v3",
        "v_add_nc_u32 v4, s12, v5",
        "v_bfrev_b32 v3, v4",
        "v_readfirstlane_b32 s13, v3",
        "v_mov_b32 v7, s13",
        "v_bfrev_b32 v7, v7",
    ]
    for label, tail in [
        ("kept", ["v_sub_nc_u32 v3, v4, v7", "v_mov_b32 v5, 0"]),
        ("reversed", ["v_sub_nc_u32 v3, v7, v4"]),
        ("xor", ["v_xor_b32 v3, v7, v4"]),
        ("common", ["v_xor_b32 v3, s12, v7"]),
        ("product", ["v_mul_lo_u32 v3, v4, v7"]),
    ]:
        yield label, wrap(shape, head + tail)
    # A broadcast affecting an address must be visible before the store.
    # XOR is a bijection within one wave, so every dword has one writer.
    moved = list(
        wrap(
            shape,
            head + ["v_sub_nc_u32 v3, v4, v7", "v_and_b32 v10, 7, v7", "v_xor_b32 v11, v10, v24"],
        )
    )
    moved[-3] = "v_lshlrev_b32 v26, 2, v11"
    yield "address", tuple(moved)
    before = ["v_bfrev_b32 v7, v24", "v_readfirstlane_b32 s12, v24"]
    add = ["v_add_nc_u32 v3, s12, v24", "v_readfirstlane_b32 s12, v3"]
    yield "outside", wrap(shape, before + add + ["v_add_nc_u32 v3, s12, v7"])
    yield "dead-call", wrap(shape, before + add * 13 + ["v_mov_b32 v3, s12"])
    for steps in (11, 12, 13, 14):
        yield (
            f"limit-{steps}",
            wrap(
                shape,
                ["v_add_nc_u32 v3, s0, v24"]
                + [f"v_xor_b32 v3, s{i % 4}, v3" for i in range(steps - 1)]
                + ["v_readfirstlane_b32 s12, v3", "v_mov_b32 v3, s12"],
            ),
        )


def inputs():
    for shape in [(64, 1, 1), (128, 1, 1), (4, 8, 4), (12, 8, 2), (16, 16, 4)]:
        for label, code in programs(shape):
            for guest, cap in ((64, 32), (64, 64), (32, 32), (32, 64)):
                yield (
                    label,
                    guest,
                    cap,
                    shape,
                    code,
                    SEEDS + ((0xFFFFFFFF, 0, 0x80000000, 0x7FFFFFFF),),
                    24,
                )


def rev(n):
    return int(f"{n:032b}"[::-1], 2)


def reference(label, dims, guest, root):
    result = []
    for out in range(prod(dims)):
        leader = out - out % guest
        q = rev(root[0] ^ leader)
        r = (3 * leader - 2 + q) & W
        i = out ^ (r & 7) if label == "address" else out
        x = (3 * i - 2 + q) & W
        if label.startswith("limit-"):
            value = (leader + root[0]) & W
            for j in range(int(label.split("-")[1]) - 1):
                value ^= root[j % 4]
        else:
            value = {
                "kept": 3 * (i - leader),
                "reversed": 3 * (leader - i),
                "address": 3 * (i - leader),
                "xor": x ^ r,
                "product": x * r,
                "common": q ^ r,
                "outside": rev(i) + 2 * leader,
                "dead-call": 14 * leader,
            }[label]
        result.append(value & W)
    return result


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
