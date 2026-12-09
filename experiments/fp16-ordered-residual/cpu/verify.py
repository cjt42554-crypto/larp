#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check ordered FastTwoSum at the bit level against an exact integer lattice."""

import argparse
from itertools import islice, product
from pathlib import Path
from random import Random
import struct
import subprocess
import sys


from f16_oracle import _finite_units, fma_bits, matches, vector_sets


ROW = struct.Struct("<8I4H")
MAGNITUDE = 0x7fffffff
INFINITY = 0x7f800000
NEG_ZERO = 0x80000000


def f32_nan(bits):
    return bits & MAGNITUDE > INFINITY


def lattice32(bits):
    """Return a finite binary32 number in units of 2**-48."""
    exponent = (bits >> 23) & 255
    fraction = bits & 0x7fffff
    if exponent == 0:
        assert fraction == 0, f"unexpected f32 subnormal {bits:08x}"
        return 0
    assert exponent < 255, f"nonfinite f32: {bits:08x}"
    significand = fraction | 0x800000
    shift = exponent - 102
    if shift < 0:
        units = significand >> -shift
        assert units << -shift == significand, f"outside the f16 lattice: {bits:08x}"
    else:
        units = significand << shift
    return -units if bits & NEG_ZERO else units


def check_row(inputs, result):
    a, b, c = inputs
    p, s, plain, hi, lo, z, e, odd, rne, got_rne, rtz, got_rtz = result
    assert s == plain or (f32_nan(s) and f32_nan(plain)), "fused vs. unfused f32 sum"
    expected_rne, expected_rtz = fma_bits(a, b, c, "rne"), fma_bits(a, b, c, "rtz")
    assert matches(expected_rne, rne) and matches(expected_rtz, rtz), "rational vs. SoftFloat"
    assert matches(expected_rne, got_rne) and matches(expected_rtz, got_rtz), "ordered FMA output"

    if any(value & 0x7fff >= 0x7c00 for value in inputs):
        assert (s & MAGNITUDE) >= INFINITY, "finite result for special input"
        assert f32_nan(e), "nonfinite residual must be unordered"
        assert odd == s, "special result was adjusted"
        return 0, 0, s == NEG_ZERO, s == 0, 0, 0

    p_units = _finite_units(a) * _finite_units(b)
    c_units = _finite_units(c) << 24
    assert lattice32(p) == p_units, "f32 product was inexact"
    addend_first = abs(p_units) < abs(c_units)
    h, low = (c_units, p_units) if addend_first else (p_units, c_units)
    assert (lattice32(hi), lattice32(lo)) == (h, low), "abs magnitude sorting"
    s_units = lattice32(s)
    z_units = lattice32(z)
    e_units = lattice32(e)
    assert z_units == s_units - h, "sum - hi was inexact"
    assert e_units == low - z_units, "lo - (sum - hi) was inexact"
    assert s_units + e_units == p_units + c_units, "residual reconstruction"
    if not e_units:
        assert odd == s, "exact result changed"
    else:
        odd_units = lattice32(odd)
        assert odd & 1, "inexact sum was not made odd"
        exact = p_units + c_units
        assert (abs(odd_units - exact) <= abs(s_units - exact) if s & 1 else
                (odd_units > s_units) == (e_units > 0)), "wrong side of rounding boundary"
    return 1, e_units != 0, s == NEG_ZERO, s == 0, addend_first, abs(p_units) == abs(c_units)


def named_inputs(extra):
    yield from vector_sets().items()  # Identical seed and ordering to the previous experiment.
    rng = Random(754)
    yield "extra_full", ((rng.getrandbits(16), rng.getrandbits(16), rng.getrandbits(16))
                         for _ in range(extra))

    def signed(bits):
        return tuple(x | sign for x in bits for sign in (0, 0x8000))

    # Cross zero, the half subnormal boundary, equal magnitudes and overflow.
    ab = signed((0x0000, 0x0001, 0x0002, 0x03fe, 0x03ff, 0x0400, 0x0401,
                 0x37ff, 0x3800, 0x3801, 0x3bff, 0x3c00, 0x3c01, 0x4000, 0x7bff))
    c = signed((0x0000, 0x0001, 0x0002, 0x03fe, 0x03ff, 0x0400, 0x0401,
                0x37ff, 0x3800, 0x3bff, 0x3c00, 0x3c01, 0x7bff))
    yield "half_boundaries", product(ab, ab, c)


def verify(name, inputs, checker):
    inputs = iter(inputs)
    count = 0
    totals = [0] * 6
    while packet := list(islice(inputs, 32768)):
        words = b"".join(struct.pack("<3H", *case) for case in packet)
        data = subprocess.run([checker], input=words, check=True, stdout=subprocess.PIPE).stdout
        assert len(data) == len(packet) * ROW.size
        for case, result in zip(packet, ROW.iter_unpack(data), strict=True):
            try:
                counts = check_row(case, result)
            except AssertionError as error:
                operands = " ".join(f"{bits:04x}" for bits in case)
                raise AssertionError(f"{name}: {operands}: {error}") from error
            for index, value in enumerate(counts):
                totals[index] += value
        count += len(packet)
    print(f"{name}\t{count}\t" + "\t".join(map(str, totals)), flush=True)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    parser.add_argument("--extra", type=int, default=1_000_000)
    args = parser.parse_args()
    print("suite\ttriples\tfinite\tnonzero_residual\tneg_zero_sum\tpos_zero_sum\taddend_first\tabs_equal")
    total = sum(verify(name, inputs, args.checker.resolve()) for name, inputs in named_inputs(args.extra))
    print(f"{total} triples, {2 * total} half results, no mismatches.", file=sys.stderr)


if __name__ == "__main__":
    main()
