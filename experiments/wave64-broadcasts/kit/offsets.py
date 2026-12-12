#!/usr/bin/env python3
"""A four-byte raw buffer scalar offset contributed by lane 34 of every guest wave."""

from fixtures import SEEDS, wrap, generate, W
from math import prod
import sys


def inputs():
    for dims in ((64, 1, 1), (16, 8, 1), (12, 8, 2)):
        for cap in (32, 64):
            for what in ("live", "dead", "none", "plain"):
                body = ["v_and_b32 v22, 63, v24", "v_cmp_eq_u32_e64 s[6:7], 34, v22"]
                if what in ("live", "dead"):
                    body += ["v_add_nc_u32 v8, s0, v24", "v_readfirstlane_b32 s12, v8"]
                body += [
                    "v_add_nc_u32 v3, s12, v24" if what == "live" else "v_add_nc_u32 v3, s1, v24"
                ]
                code = list(wrap(dims, body))
                if what != "plain":
                    code[-2] = "buffer_store_dword v3, v26, s[8:11], s7 offen"
                yield "offset-" + what, 64, cap, dims, tuple(code), SEEDS, 32


def reference(label, dims, guest, root):
    # Check only the intersection [1, n) written by either possible shift.
    return [
        ((root[0] + (k // guest) * guest if label == "offset-live" else root[1]) + k) & W
        for k in range(
            1 if label == "offset-plain" else 0, prod(dims) - (0 if label == "offset-plain" else 1)
        )
    ]


if __name__ == "__main__":
    generate(sys.argv[1], inputs())
