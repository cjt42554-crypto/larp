#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact binary16 fused multiply-add and deterministic test inputs."""

from itertools import product
from random import Random


SIGN = 0x8000
INFINITY = 0x7C00
MAX_FINITE = 0x7BFF
QUIET_NAN = 0x7E00
MAGNITUDE = SIGN - 1
FRACTION = 0x03FF

ISSUE_CASES = (
    (0x3E00, 0x3C01, 0x8001),
    (0x3802, 0x4100, 0x0001),
    (0x4450, 0x40E0, 0x8002),
)


def is_nan(bits):
    return (bits & MAGNITUDE) > INFINITY


def is_subnormal(bits):
    return 0 < (bits & MAGNITUDE) < 0x0400


def matches(expected, actual):
    """Compare every bit except the payload and sign of a NaN."""
    return expected == actual or (is_nan(expected) and is_nan(actual))


def _finite_units(bits):
    """Return a finite binary16 value in units of 2**-24."""
    exponent = (bits >> 10) & 31
    fraction = bits & FRACTION
    magnitude = ((1024 + fraction) << (exponent - 1)) if exponent else fraction
    return -magnitude if bits & SIGN else magnitude


def _fused_units(a, b, c):
    """Return (signed integer in units of 2**-48, bits if zero/nonfinite)."""
    a_abs, b_abs, c_abs = (bits & MAGNITUDE for bits in (a, b, c))
    product_sign = (a ^ b) & SIGN
    if max(a_abs, b_abs, c_abs) > INFINITY:
        return 0, QUIET_NAN
    if INFINITY in (a_abs, b_abs):
        if not a_abs or not b_abs or (c_abs == INFINITY and product_sign != (c & SIGN)):
            return 0, QUIET_NAN
        return 0, product_sign | INFINITY
    if c_abs == INFINITY:
        return 0, c
    units = _finite_units(a) * _finite_units(b) + (_finite_units(c) << 24)
    # An exact zero has a negative sign only when both addends are negative zero.
    zero_sign = product_sign & c & SIGN if c_abs == 0 else 0
    return units, zero_sign


def _half_shift(magnitude):
    # Retain eleven significand bits, with a minimum spacing of 2**-24.
    return max(24, magnitude.bit_length() - 11)


def _significand(magnitude, shift, rounding):
    unit = 1 << shift
    value, remainder = divmod(magnitude, unit)
    if rounding == 'rne' and (2 * remainder > unit or (2 * remainder == unit and value & 1)):
        value += 1
    return value


def _narrow(units, rounding):
    magnitude = abs(units)
    shift = _half_shift(magnitude)
    significand = _significand(magnitude, shift, rounding)
    # A carry into the next binade or out of the subnormals contributes
    # directly to the encoded exponent via the addition.
    bits = ((shift - 24) << 10) + significand
    if bits >= INFINITY:
        bits = INFINITY if rounding == 'rne' else MAX_FINITE
    return bits | (SIGN if units < 0 else 0)


def _fma_bits(a, b, c, rounding, intermediate):
    if rounding not in ('rne', 'rtz'):
        raise ValueError(f'unsupported rounding mode {rounding!r}')
    units, special = _fused_units(a, b, c)
    if not units:
        return special
    if intermediate:
        magnitude = abs(units)
        # The nonzero exact sum of binary16 inputs is at least 2**-48 and
        # at most 65504**2 + 65504, so it is comfortably in f32's normal range.
        shift = max(0, magnitude.bit_length() - 24)
        magnitude = _significand(magnitude, shift, 'rne') << shift
        units = -magnitude if units < 0 else magnitude
    return _narrow(units, rounding)


def fma_bits(a, b, c, rounding='rne'):
    """Round a*b+c once to binary16, preserving subnormal inputs and outputs."""
    return _fma_bits(a, b, c, rounding, intermediate=False)


def f32_then_f16_bits(a, b, c, rounding='rne'):
    """Round a*b+c to f32 nearest-even and then narrow to binary16."""
    return _fma_bits(a, b, c, rounding, intermediate=True)


def _signed_operands(a, b):
    yield a, b
    yield a ^ SIGN, b
    yield a, b ^ SIGN
    yield a ^ SIGN, b ^ SIGN


def _midpoint_products(rng, count):
    """Find finite positive products that lie halfway between two half values."""
    seen = set()
    while len(seen) < count:
        a, b = rng.randrange(1, INFINITY), rng.randrange(1, INFINITY)
        units = _finite_units(a) * _finite_units(b)
        # Include the RNE overflow threshold (65520).
        shift = _half_shift(units)
        if units <= (65520 << 48) and units % (1 << shift) == (1 << (shift - 1)):
            pair = (a, b)
            if pair not in seen:
                seen.add(pair)
                yield pair


def _moderate_bits(rng):
    # Unbiased exponent in [-5, 5], with uniform fraction and sign.
    return (rng.getrandbits(1) << 15) | (rng.randrange(10, 21) << 10) | rng.getrandbits(10)


def vector_sets(seed=4184):
    """Generate named input sets with explicit sampling and no external data."""
    rng = Random(seed)
    special_values = (
        0x0000, 0x8000, 0x0001, 0x8001, 0x03FF, 0x83FF, 0x0400, 0x8400,
        0x3800, 0xB800, 0x3C00, 0xBC00, 0x7BFF, 0xFBFF, 0x7C00, 0xFC00,
        0x7C01, 0xFC01, 0x7E00, 0xFE00,
    )
    small_addends = (0x0000, 0x8000, 0x0001, 0x8001, 0x0002, 0x8002)
    midpoint = [
        (a, b, c)
        for positive_a, positive_b in _midpoint_products(rng, 256)
        for a, b in _signed_operands(positive_a, positive_b)
        for c in small_addends
    ]
    exact_product = [
        (a, b, c)
        for positive_a in (0x0400, 0x3800, 0x3C00, 0x4000, 0x4400, 0x6400)
        for positive_b in (0x0001, 0x03FF, 0x0400, 0x3C00, 0x3C01, 0x3FFF, 0x7BFF)
        for a, b in _signed_operands(positive_a, positive_b)
        for c in small_addends
    ]
    return {
        'issue': list(ISSUE_CASES),
        'specials': list(product(special_values, repeat=3)),
        'midpoint': midpoint,
        'exact_product': exact_product,
        'random_full': [
            (rng.getrandbits(16), rng.getrandbits(16), rng.getrandbits(16))
            for _ in range(24_000)
        ],
        'random_moderate': [
            (_moderate_bits(rng), _moderate_bits(rng), _moderate_bits(rng))
            for _ in range(24_000)
        ],
    }


if __name__ == '__main__':
    for mode in ('rne', 'rtz'):
        print(mode)
        for name, triples in vector_sets().items():
            mismatches = sum(
                not matches(fma_bits(*triple, mode), f32_then_f16_bits(*triple, mode))
                for triple in triples
            )
            print(f'{name:16s} {len(triples):6d}  f32 then f16 mismatches {mismatches:5d}')
