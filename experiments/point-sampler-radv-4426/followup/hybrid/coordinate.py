#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the signed integer shader against an independent fixed-point oracle."""
from argparse import ArgumentParser
import csv
from fractions import Fraction
from pathlib import Path
import random
import struct


DIMENSION_MAX = 16384
LIMIT_BITS = 0x41200000  # 10.0


def bits(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def fp32(word):
    return struct.unpack("<f", struct.pack("<I", word))[0]


def fixed_point_reference(word, dimension):
    scaled = Fraction.from_float(fp32(word)) * dimension
    return round(scaled * 256) // 256


def integer_candidate(word, dimension):
    """The two signed products preserve the mathematical quotient of a wider product."""
    assert 1 <= dimension <= DIMENSION_MAX and word & 0x7fffffff <= LIMIT_BITS
    magnitude = (word & 0x7fffff) | 0x800000
    mantissa = -magnitude if word >> 31 else magnitude
    exponent = (word >> 23) & 0xff
    coarse_product = (mantissa >> 11) * dimension
    fine_product = (mantissa & 0x7ff) * dimension
    assert -(1 << 31) <= coarse_product < 1 << 31
    assert 0 <= fine_product < 1 << 31
    fixed512_floor = (coarse_product + (fine_product >> 11)) >> min(130 - exponent, 31)
    return (fixed512_floor + 1) >> 9


def addressed(index, width, mode):
    """D3D point addressing on the final signed integer tap."""
    if mode == "wrap":
        return index % width
    if mode == "mirror":
        m = index % (2 * width)
        return min(m, 2 * width - m - 1)
    if mode == "mirror_once":
        index = max(index, -index - 1)
    if mode == "border" and not 0 <= index < width:
        return -1
    return max(0, min(index, width - 1))


def candidates(width):
    # Test both neighbors of every listed dyadic threshold, including the negative
    # edge closest to zero and edges around one or more wrap periods.
    edges = {
        0, 1, -1, 2, -2, width // 2, -(width // 2),
        width - 1, width, width + 1, 1 - width, -width, -width - 1,
        2 * width - 1, 2 * width, -2 * width, 8 * width, -8 * width, 10 * width,
    }
    w = set()
    for edge in edges:
        threshold = Fraction(512 * edge - 1, 512 * width)
        nearest = bits(float(threshold))
        w.update(word for word in (nearest-2, nearest-1, nearest, nearest+1, nearest+2)
                 if word & 0x7fffffff <= LIMIT_BITS)
    highlights = (
        0, 1, 0x007fffff, 0x00800000, 0x3a800000, 0x3b000000,
        0x3c4c5f92, 0x3f000000, 0x3f7fffff, 0x3f800000, 0x3f800001,
        0x40000000, 0x40800000, 0x41000000, LIMIT_BITS-1, LIMIT_BITS,
    )
    w.update(x | sign for x in highlights for sign in (0, 0x80000000))
    return w


def check_host_centers():
    """Check margin from any subtexel edge after normalizing back to an f32 coordinate."""
    largest_error = 0.0
    total = 0
    for width in (1, 2, 3, 7, 16, 20, 40, 80, 257, 1280, 1536, 16383, 16384):
        for word in candidates(width):
            index = integer_candidate(word, width)
            center = fp32(bits((index + 0.5) / width))
            nearest = fixed_point_reference(bits(center), width)
            assert nearest == index, (index, nearest, width, f"{word:08x}")
            largest_error = max(largest_error, abs(center * width - (index + 0.5)))
            # A host that performs normal integer point address processing must
            # see the same coordinate, including if a shader offset follows.
            for offset in (-8, -1, 0, 1, 7):
                for mode in ("wrap", "mirror", "mirror_once", "clamp", "border"):
                    assert addressed(nearest + offset, width, mode) == addressed(
                        index + offset, width, mode
                    )
                    total += 1
    print(f"{total:,} center/address/offset checks; maximum f32 reconstruction error "
          f"{largest_error:.8f} texels")


def check_native(path):
    with open(path, newline="") as table:
        rows = list(csv.DictReader(table, delimiter="\t"))
    count = 0
    for row in rows:
        if int(row["trunc"]):
            continue
        width, word = int(row["width"]), int(row["u"], 16)
        expected = integer_candidate(word, width)
        sampled = fp32(int(row["native_fixture_sampler"], 16))
        assert 0 <= expected < width and expected == sampled, row
        count += 1
    print(f"{count:,} direct gfx1036 non-truncating reads matched")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path)
    parser.add_argument("--random", type=int, default=32768)
    args = parser.parse_args()

    corpus = []
    for width in range(1, DIMENSION_MAX + 1):
        corpus.extend((width, word) for word in sorted(candidates(width)))
    rng = random.Random(4426)
    for _ in range(args.random):
        width = rng.randrange(1, DIMENSION_MAX + 1)
        word = rng.randrange(0, LIMIT_BITS + 1) | rng.choice((0, 0x80000000))
        corpus.append((width, word))
    failures = 0
    for width, word in corpus:
        got = integer_candidate(word, width)
        want = fixed_point_reference(word, width)
        if got != want:
            failures += 1
            if failures <= 10:
                print(f"bad {width} 0x{word:08x} candidate {got} versus rational {want}")
    assert failures == 0
    print(f"{len(corpus):,} signed integer results matched fixed-point nearest-even "
          f"for every width 1 to {DIMENSION_MAX:,}")
    check_host_centers()
    if args.native:
        check_native(args.native)


if __name__ == "__main__":
    main()
