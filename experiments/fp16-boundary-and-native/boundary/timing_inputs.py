#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Produce exact outputs and branch occurrence counts for two packed-FMA workloads."""

from pathlib import Path

from f16_oracle import _fused_units, _significand, fma_bits

PROFILES = {
    "ordinary": (0x28002400, 0xBD003C00, 0xBC003C00),
    # In lane zero the product is exactly half a half-precision step at each
    # accumulator and its initial tie rounds back to the same even half.
    "midpoints": (0x20002000, 0x2C002C00, 0x3C003C00),
}


def sum_bits(a, b, c):
    units, special = _fused_units(a, b, c)
    if units == 0:
        assert special in (0, 0x8000)
        return special << 16
    magnitude = abs(units)
    shift = max(0, magnitude.bit_length() - 24)
    rounded = _significand(magnitude, shift, "rne") << shift
    exponent = rounded.bit_length() - 1
    frac = (rounded >> (exponent - 23) if exponent >= 23 else rounded << (23 - exponent))
    return ((units < 0) << 31) | ((exponent - 48 + 127) << 23) | (frac & 0x7fffff)


def gate(a, b, c):
    magnitude = sum_bits(a, b, c) & 0x7FFFFFFF
    return 0x33000000 <= magnitude <= 0x477FF000 and (
        magnitude & 0x1FFF == (0x1000 if magnitude >= 0x38800000 else 0)
    )


def simulate(inputs, dependent):
    output = []
    occupancy = [[0, 0] for _ in range(32)]
    for lane in range(8):
        salt = lane | lane << 16
        a, b, c = (inputs[0] | salt, inputs[1], inputs[2] | salt)
        accumulators = [c ^ (j * 0x00100010) for j in range(4)]
        for step in range(32):
            acc = 0 if dependent else step % 4
            result = []
            for half, shift in enumerate((0, 16)):
                triple = tuple((bits >> shift) & 0xFFFF for bits in (a, b, accumulators[acc]))
                assert all(0 < (word >> 10) & 31 < 31 for word in triple)
                result.append(fma_bits(*triple))
                assert 0 < (result[-1] >> 10) & 31 < 31
                occupancy[step][half] += gate(*triple)
            accumulators[acc] = result[0] | result[1] << 16
        output.append(" ".join(f"{x:08x}" for x in accumulators))
    return "\n".join(output) + "\n", occupancy


if __name__ == "__main__":
    root = Path("oracle")
    root.mkdir(exist_ok=True)
    print("profile\tshape\tinput\tcorrected_distinct_lanes\tlanes\twave_hit\twave_branches\tmixed_waves")
    for label, inputs in PROFILES.items():
        profile = root / label
        profile.mkdir(exist_ok=True)
        for shape in ("dependent", "independent"):
            result, occupancy = simulate(inputs, shape == "dependent")
            (profile / f"{shape}.expected").write_text(result)
            encoded = ",".join(f"{x:08x}" for x in inputs)
            paths = sum(occupancy, [])
            print(f"{label}\t{shape}\t{encoded}\t{sum(paths)}\t512\t"
                  f"{sum(k > 0 for k in paths)}\t{len(paths)}\t{sum(0 < k < 8 for k in paths)}")
