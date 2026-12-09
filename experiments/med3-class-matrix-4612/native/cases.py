#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic bit patterns for the native and translated probes."""

from itertools import permutations


PZ = 0x00000000
NZ = 0x80000000
PI = 0x7f800000
NI = 0xff800000
Q1 = 0x7fc12345
Q2 = 0xffc54321
Q3 = 0x7fffffff
S1 = 0x7f812345
S2 = 0xff823456
NEG = 0xbf800000
POS = 0x3f800000
SD = 1
NSD = 0x80000001
LD = 0x007fffff
LN = 0x00800000


def cases():
    groups = (
        ("ordinal", (0xc0000000, POS, 0x40400000)),
        ("infinities", (NI, NEG, PI)),
        ("infinity-duplicate", (NI, PI, PI)),
        ("zero-infinities", (NI, NZ, PI)),
        ("zeros-negative", (NEG, NZ, PZ)),
        ("zeros-positive", (POS, NZ, PZ)),
        ("zeros-negative-infinity", (NI, NZ, PZ)),
        ("zeros-positive-infinity", (PI, NZ, PZ)),
        ("zero-majority-negative", (NZ, NZ, PZ)),
        ("zero-majority-positive", (NZ, PZ, PZ)),
        ("zero-all-negative", (NZ, NZ, NZ)),
        ("zero-all-positive", (PZ, PZ, PZ)),
        ("qnan-zeros", (Q1, NZ, PZ)),
        ("negative-qnan-zeros", (Q2, NZ, PZ)),
        ("qnan-numbers", (Q1, NEG, POS)),
        ("qnan-infinities", (Q1, NI, PI)),
        ("qnan-pair-negative-zero", (Q1, Q2, NZ)),
        ("qnan-pair-positive-zero", (Q1, Q2, PZ)),
        ("qnan-pair-number", (Q1, Q2, POS)),
        ("qnan-triplet", (Q1, Q2, Q3)),
        ("snan-zeros", (S1, NZ, PZ)),
        ("negative-snan-zeros", (S2, NZ, PZ)),
        ("snan-numbers", (S1, NEG, POS)),
        ("snan-infinities", (S1, NI, PI)),
        ("snan-qnan-number", (S1, Q2, POS)),
        ("snan-pair-number", (S1, S2, POS)),
        ("snan-qnan-triplet", (S1, Q1, Q2)),
        ("denorm-straddle", (NSD, PZ, SD)),
        ("denorm-positive-edge", (SD, LD, LN)),
        ("denorm-negative-edge", (NSD, LD | NZ, LN | NZ)),
        ("denorm-positive-bound", (NZ, SD, POS)),
        ("denorm-negative-bound", (NEG, NSD, PZ)),
        ("qnan-denorms", (Q1, NSD, LD)),
        ("snan-denorms", (S1, NSD, LD)),
    )
    for label, operands in groups:
        for i, args in enumerate(dict.fromkeys(permutations(operands))):
            yield f"{label}.{i}", args
