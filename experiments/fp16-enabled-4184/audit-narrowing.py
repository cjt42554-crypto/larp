#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the physical wave64 narrowing trace against direct rational rounding."""

import argparse
import csv
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from struct import Struct, unpack

LANES = 64


def narrow_nearest_even(word):
    sign = (word >> 16) & 0x8000
    exponent = (word >> 23) & 0xff
    fraction = word & 0x7f_ffff
    if exponent == 255:
        payload = (fraction >> 13) | 0x200 if fraction else 0
        return sign | 0x7c00 | payload
    if exponent == 0:
        # The largest binary32 subnormal is smaller than half of 2^-24.
        return sign
    significand = (1 << 23) | fraction
    spacing_exponent = max(exponent - 127, -14) - 10
    exact = significand * Fraction(2) ** (exponent - 150 - spacing_exponent)
    return sign | min(0x7c00, ((spacing_exponent + 24) << 10) + round(exact))


def extract(capture, table):
    words = [int(line, 16) for line in (capture / "inputs.txt").read_text().splitlines()]
    raw = (capture / "narrowing.bin").read_bytes()
    lane_control = (capture / "lane-control.bin").read_bytes()
    assert list(unpack("<64I", lane_control)) == list(range(LANES))
    row_struct = Struct("<64I")
    with table.open("w", newline="") as output:
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        writer.writerow(("input", "even_lane", "odd_lane"))
        for word, lanes in zip(words, row_struct.iter_unpack(raw), strict=True):
            even, odd = lanes[:2]
            assert lanes == (even, odd) * (LANES // 2), f"lane mismatch for {word:08x}"
            writer.writerow((f"{word:08x}", f"{even:04x}", f"{odd:04x}"))
    print(f"Original pre-reduction SHA-256 {sha256(raw).hexdigest()}")


def audit(table, raw_sha):
    row_struct = Struct("<64I")
    digest = sha256()
    total = 0
    signed_inputs = set()
    with table.open(newline="") as data:
        reader = csv.DictReader(data, delimiter="\t")
        for row in reader:
            values = [int(row[key], 16) for key in ("input", "even_lane", "odd_lane")]
            word, even, odd = values
            with_sign = word | 0x8000_0000
            assert (even, odd) == (narrow_nearest_even(word), narrow_nearest_even(with_sign)), row
            digest.update(row_struct.pack(*((even, odd) * (LANES // 2))))
            signed_inputs.update((word, with_sign))
            total += 1
    assert total == 5188
    assert len(signed_inputs) == 10356
    assert digest.hexdigest() == raw_sha
    print(f"{total * LANES:,} lane words matched across {total:,} dispatches and {len(signed_inputs):,} distinct f32 inputs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path)
    parser.add_argument("raw_sha")
    parser.add_argument("--capture", type=Path)
    options = parser.parse_args()
    if options.capture:
        extract(options.capture, options.table)
    audit(options.table, options.raw_sha)


if __name__ == "__main__":
    main()
