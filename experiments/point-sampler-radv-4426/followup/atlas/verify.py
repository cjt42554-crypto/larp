#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Recompute the n.8 indices from the exact binary32 coordinate in each row."""

import argparse
import csv
import struct
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

SHAPES = {(160, 96), (192, 80), (157, 93)}
CLASSES = ('corner', 'corner_group8', 'center', 'x_guard', 'y_guard', 'xy_guard')


def rounded_index(bits, dimension):
    number = struct.unpack('>f', bytes.fromhex(bits))[0]
    fixed = round(Fraction(number) * dimension * 256)
    return min(dimension - 1, max(0, fixed // 256))


def verify(filename):
    groups, counts = defaultdict(set), defaultdict(Counter)
    with filename.open() as stream:
        for row in csv.DictReader(stream, delimiter='\t'):
            base = (int(row['base_w']), int(row['base_h']))
            level = int(row['mip'])
            width, height = (n >> level for n in base)
            assert base in SHAPES and 0 <= level < 5
            assert (width, height) == (int(row['width']), int(row['height']))
            pattern, variant = row['class'], row['path']
            assert pattern in CLASSES and variant in {'listed', 'plain'}
            axis_pair = (int(row['ix']), int(row['iy']))
            seen = groups[base, level, pattern, variant]
            assert axis_pair not in seen
            seen.add(axis_pair)
            wanted = (rounded_index(row['u_bits'], width), rounded_index(row['v_bits'], height))
            if pattern in ('corner', 'corner_group8', 'center'):
                assert wanted == axis_pair
            marker = int(row['marker'])
            x, y, mip = marker & 255, (marker >> 8) & 1023, marker >> 18
            assert mip == level and x < width and y < height
            counter = counts[variant, pattern]
            counter['samples'] += 1
            counter['x_wrong'] += x != wanted[0]
            counter['y_wrong'] += y != wanted[1]
            counter['either_wrong'] += (x, y) != wanted
    assert len(groups) == len(SHAPES) * 5 * len(CLASSES) * 2
    for ((width, height), level, _, _), seen in groups.items():
        width, height = width >> level, height >> level
        assert len(seen) == max(width, height)
        assert {x for x, _ in seen} == set(range(width))
        assert {y for _, y in seen} == set(range(height))
    return counts


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('readbacks', type=Path, nargs='+')
    print('file\tvariant\tclass\tsamples\tx_wrong\ty_wrong\teither_wrong')
    for path in cli.parse_args().readbacks:
        counts = verify(path)
        for variant in ('plain', 'listed'):
            for pattern in CLASSES:
                count = counts[variant, pattern]
                print(path.as_posix(), variant, pattern, count['samples'], count['x_wrong'],
                      count['y_wrong'], count['either_wrong'], sep='\t')
