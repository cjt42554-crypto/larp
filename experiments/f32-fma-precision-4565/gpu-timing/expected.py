#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact values for the normal finite f32 timing workload."""

import argparse
from fractions import Fraction
from pathlib import Path
from struct import pack, unpack


def normal_value(bits):
    exponent = (bits >> 23) & 255
    assert 0 < exponent < 255 and bits >> 31 == 0
    mantissa = (1 << 23) | (bits & ((1 << 23) - 1))
    return Fraction(mantissa) * Fraction(2) ** (exponent - 150)


def exact_normal_bits(value):
    # Float conversion only proposes an encoding; the exact rational verifies it.
    bits, = unpack("<I", pack("<f", float(value)))
    assert normal_value(bits) == value
    return bits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    steps = 0
    for shape in ("dependent", "independent"):
        rows = []
        for lane in range(8):
            salt = lane << 15
            a_initial, b_initial, c = 0x3D000000 | salt, 0x3FA00000, 0x3F400000 | salt
            accumulators = [c ^ (i << 16) for i in range(4)]
            for i in range(32):
                a = a_initial ^ (i << 18)
                b = b_initial ^ (int(f"{i:05b}"[::-1], 2) << 16)
                j = i % 4 if shape == "independent" else 0
                product = normal_value(a) * normal_value(b)
                exact_normal_bits(product)
                accumulators[j] = exact_normal_bits(product + normal_value(accumulators[j]))
                steps += 1
            rows.append(" ".join(f"{v:08x}" for v in accumulators))
        (args.output / f"{shape}.expected").write_text("\n".join(rows) + "\n")
    print(f"{steps} finite f32 arithmetic steps match the exact oracle in both models")


if __name__ == "__main__":
    main()
