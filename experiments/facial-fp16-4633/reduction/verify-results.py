#!/usr/bin/env python3
"""Recheck individual readback words with Python's independent binary16 pack."""

import argparse
import csv
from itertools import groupby
from pathlib import Path
import struct


SENTINEL = 0x55AA5AA5


def half_value(word):
    return struct.unpack("<e", word.to_bytes(2, "little"))[0]


def half_bits(value):
    return int.from_bytes(struct.pack("<e", value), "little")


def term(pattern, lane, a, b):
    if pattern == "mixed":
        x = lane * a + b
        sign = (x & 0x2000) << 2
    elif pattern == "pairs":
        x = (lane // 2) * a + b
        sign = (lane % 2) << 15
    else:
        raise ValueError(pattern)
    return sign | (0x2000 + (x & 0x1FFF))


def tree(pattern, mask, a, b):
    terms = [term(pattern, lane, a, b) if mask >> lane & 1 else 0 for lane in range(64)]
    while len(terms) > 1:
        terms = [half_bits(half_value(x) + half_value(y)) for x, y in zip(terms[::2], terms[1::2])]
    return terms[0]


def case_key(row):
    return row["pattern"], int(row["case"]), int(row["mask"], 16), int(row["a"]), int(row["b"])


def verify(path):
    active_count = 0
    inactive_count = 0
    negative_cases = 0
    positive_cases = 0
    cancelled_cases = 0
    empty_cases = 0
    single_round_differences = 0
    records = set()
    with path.open(newline="") as stream:
        for key, group in groupby(csv.DictReader(stream, delimiter="\t"), case_key):
            pattern, index, mask, a, b = key
            assert (pattern, index) not in records, key
            records.add((pattern, index))
            reduced = tree(pattern, mask, a, b)
            single_round = half_bits(sum(half_value(term(pattern, lane, a, b))
                                         for lane in range(64) if mask >> lane & 1))
            single_round_differences += bool(mask) and reduced != single_round
            empty_cases += mask == 0
            negative_cases += bool(mask) and reduced >= 0x8000
            positive_cases += bool(mask) and 0 < reduced < 0x8000
            cancelled_cases += bool(mask) and reduced & 0x7FFF == 0
            lanes = []
            for row in group:
                lane = int(row["lane"])
                lanes.append(lane)
                active = mask >> lane & 1
                assert int(row["active"]) == active, row
                want = reduced if active else SENTINEL
                assert int(row["want"], 16) == want, (key, row, hex(want))
                assert int(row["got"], 16) == want, (key, row, hex(want))
                active_count += active
                inactive_count += 1 - active
            assert lanes == list(range(64)), (key, lanes)
    assert records, path
    return (len(records), active_count, inactive_count, positive_cases, negative_cases,
            cancelled_cases, empty_cases, single_round_differences)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    args = parser.parse_args()
    print("file\tdispatches\tactive\tinactive\tpositive\tnegative\tcancelled\tempty\tone_round_diff")
    for path in args.paths:
        print(path, *verify(path), sep="\t")
