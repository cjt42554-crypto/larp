#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the branch against independent integer and SoftFloat half-FMA references."""

import argparse
from itertools import islice, product
from pathlib import Path
from random import Random
import struct
import subprocess
import sys

from f16_oracle import _fused_units, _significand, matches, vector_sets

MODES = ("rne", "rtz")
EXPONENTS = (0, 1, 2, -1)
ROW = struct.Struct("<3I58H")
TRIPLE = struct.Struct("<3H")


def exact_half(units, special, scale, mode):
    """Return raw and saturated half results from the exact lattice of half operands."""
    if not units:
        if special == 0x7C00:
            return special, 0x3C00
        return special, 0
    # Work in units of 2**-49, including the smallest nonzero half product scaled by 0.5.
    scaled = units << (scale + 1)
    magnitude = abs(scaled)
    shift = max(25, magnitude.bit_length() - 11)
    mantissa = _significand(magnitude, shift, mode)
    half = min(((shift - 25) << 10) + mantissa, 0x7BFF if mode == "rtz" else 0x7C00)
    signed = half | (0x8000 if scaled < 0 else 0)
    return signed, 0 if scaled < 0 else min(half, 0x3C00)


def boundary_class(sum_bits, scale_exp, mode):
    """Check whether this rounded f32 magnitude is exactly at a half decision boundary."""
    exponent = (sum_bits >> 23 & 255) - 127 + scale_exp
    if exponent > 15 or exponent < (-25 if mode == "rne" else -24):
        return 0
    mantissa = (sum_bits & 0x7FFFFF) | 0x800000
    if exponent == 15:
        last = 0xFFF000 if mode == "rne" else 0xFFE000
        if mantissa > last:
            return 0
    shift = max(13, -1 - exponent)
    residue = mantissa % (1 << shift)
    need = residue == ((1 << (shift - 1)) if mode == "rne" else 0)
    return int(need)


def cases(extra):
    yield from vector_sets().items()
    rng = Random(754)
    yield "extra_full", (tuple(rng.getrandbits(16) for _ in range(3)) for _ in range(extra))

    def signed(bits):
        return tuple(x | sign for x in bits for sign in (0, 0x8000))

    ab = signed((0x0000, 0x0001, 0x0002, 0x03FE, 0x03FF, 0x0400, 0x0401,
                 0x37FF, 0x3800, 0x3801, 0x3BFF, 0x3C00, 0x3C01, 0x4000, 0x7BFF))
    c = signed((0x0000, 0x0001, 0x0002, 0x03FE, 0x03FF, 0x0400, 0x0401,
                0x37FF, 0x3800, 0x3BFF, 0x3C00, 0x3C01, 0x7BFF))
    yield "half_boundaries", product(ab, ab, c)

    # 0x0c01 * 0x07fe is 2**-25 - 2**-45, near each subnormal midpoint at c.
    # minsub * minsub is 2**-48, near each RTZ decision boundary at c.
    # 15 * 4368 is exactly 65520, the RNE overflow boundary.
    midpoint_factors = ((0x0C01, 0x07FE), (0x0001, 0x3800), (0x0001, 0x0001),
                        (0x4B80, 0x6C44), (0x0001, 0x8400))
    addends = (*range(0x0405), 0x07FE, 0x07FF, 0x0800, 0x3C00, 0x7BFE, 0x7BFF)
    yield "targeted_subnormal_and_overflow", (
        (a ^ sign_a, b, addend ^ sign_c)
        for a, b in midpoint_factors for addend in addends
        for sign_a, sign_c in product((0, 0x8000), repeat=2)
    )


def check(name, inputs, executable):
    stats = {(mode, exponent): [0] * 7 for mode in MODES for exponent in EXPONENTS}
    count = 0
    # Count waves in corpus order. The random cohorts have independently drawn lanes.
    wave = {mode: [0, 0, 0, 0] for mode in MODES}
    feed = iter(inputs)
    while packet := list(islice(feed, 32768)):
        data = subprocess.run([executable], input=b"".join(TRIPLE.pack(*case) for case in packet),
                              check=True, stdout=subprocess.PIPE).stdout
        assert len(data) == len(packet) * ROW.size
        for case, row in zip(packet, ROW.iter_unpack(data), strict=True):
            sum_bits, plain_sum, corrected, sf_rne, sf_rtz, *results = row
            sums_match = sum_bits == plain_sum or (
                (sum_bits & 0x7FFFFFFF) > 0x7F800000 and (plain_sum & 0x7FFFFFFF) > 0x7F800000
            )
            assert sums_match, (name, case, sum_bits, plain_sum)
            if not 0 < (sum_bits & 0x7FFFFFFF) < 0x7F800000:
                assert corrected == sum_bits
            units, special = _fused_units(*case)
            cmask = 0
            for m, (mode, soft) in enumerate(zip(MODES, (sf_rne, sf_rtz), strict=True)):
                for e, exponent in enumerate(EXPONENTS):
                    i = (m * len(EXPONENTS) + e) * 7
                    gate, chosen, full, direct, saturated, full_sat, direct_sat = results[i:i + 7]
                    expected, expected_sat = exact_half(units, special, exponent, mode)
                    if e == 0:
                        assert matches(expected, soft), (name, case, "SoftFloat", mode, soft, expected)
                        cmask |= gate << m
                    assert matches(expected, chosen), (name, case, mode, exponent, chosen, expected)
                    assert matches(expected, full), (name, case, mode, exponent, full, expected)
                    assert matches(expected_sat, saturated) and matches(expected_sat, full_sat)
                    # Preserve even the implementation-specific NaN payload and sign.
                    assert (chosen, saturated) == (full, full_sat)
                    exact_boundary = boundary_class(sum_bits, exponent, mode)
                    assert not exact_boundary or gate, (name, case, mode, exponent, sum_bits)
                    wrong_unfixed = int(not matches(expected, direct))
                    wrong_unsaturated = int(not matches(expected_sat, direct_sat))
                    values = (gate, exact_boundary, gate - exact_boundary, wrong_unfixed,
                              wrong_unsaturated, sum_bits == 0x80000000, sum_bits == 0)
                    for j, value in enumerate(values):
                        stats[(mode, exponent)][j] += value
            for m, mode in enumerate(MODES):
                for lane_count, pos in ((32, 0), (64, 2)):
                    wave[mode][pos] |= (cmask >> m) & 1
                    if count % lane_count == lane_count - 1:
                        wave[mode][pos + 1] += wave[mode][pos]
                        wave[mode][pos] = 0
            count += 1
    for (mode, exponent), row in stats.items():
        # Ignore the incomplete trailing wave for occupancy. Other counts include it.
        waves = (count // 32, wave[mode][1], count // 64, wave[mode][3]) if exponent == 0 else (0,) * 4
        fields = (name, mode, exponent, count, *row, *waves)
        print("\t".join(map(str, fields)), flush=True)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("--extra", type=int, default=1_000_000)
    args = parser.parse_args()
    print("suite\tmode\tscale_exp\ttriples\tgate\texact_boundary\tconservative\tdirect_wrong\t"
          "saturated_direct_wrong\tnegative_zero_sum\tpositive_zero_sum\twave32\twave32_hit\twave64\twave64_hit")
    count = sum(check(name, xs, args.checker.resolve()) for name, xs in cases(args.extra))
    print(f"{count:,} triples, {2*count:,} SoftFloat native FMA checks, "
          f"{16*count:,} scaled and saturated outputs checked. Zero differences.", file=sys.stderr)


if __name__ == "__main__":
    main()
