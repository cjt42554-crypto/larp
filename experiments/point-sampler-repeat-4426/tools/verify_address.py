#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check physical GPU address readbacks against a rational point-cell oracle."""

from argparse import ArgumentParser
from collections import Counter
import csv
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from itertools import product
from pathlib import Path
import re
import struct


ROOT = Path(__file__).resolve().parent.parent
VARIANTS = ("imul", "insert", "recip", "plainbits", "narrow")
ADAPTERS = ("radeon", "nvidia")
WIDTHS = (20, 80, 16384)
MODES = ("wrap", "mirror", "clamp", "mirror_once", "border")
OFFSETS = (0, -8, 7)
FLAGS = (0, 1)
CONTROL_LIMIT = 0x41200000
ROW_FIELDS = ("mode", "dimension", "offset", "trunc", "listed", "u", "word")
CLASS_COUNTS = Counter(exact=4365, gate_controls=13770, offset_fallback=225)


def f32_bits(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def f32_value(word):
    return struct.unpack("<f", struct.pack("<I", word))[0]


def corpus(width):
    base = (0.0, -0.0, -10.0, 10.0, -8.0, 8.0, -2.0, 2.0, -1.0, 1.0,
            -10.125, 10.125, float("inf"), float("-inf"))
    result = {f32_bits(value) for value in base}
    result.update((0x00000001, 0x80000001, 0x00800000, 0x80800000, 0x7fc00001))
    half = width // 2
    edges = (0, 1, -1, 2, -2, half, -half, width - 1, width, width + 1, 1 - width,
             -width, -width - 1, 2 * width, -2 * width, 8 * width, -8 * width)
    for edge in edges:
        word = f32_bits((edge - 1 / 512) / width)
        result.update(range(word - 2, word + 3))
    return result


@lru_cache
def expected_keys():
    return {(mode, width, offset, trunc, listed, word)
            for mode, width, offset, trunc, listed in product(MODES, WIDTHS, OFFSETS, FLAGS, FLAGS)
            for word in corpus(width)}


@lru_cache
def point_cell(word, width):
    coordinate = Fraction.from_float(f32_value(word))
    return round(coordinate * width * 256) // 256


def address(cell, width, mode):
    if mode == "wrap":
        return cell % width
    if mode == "mirror":
        turned = cell % (2 * width)
        return min(turned, 2 * width - turned - 1)
    if mode == "mirror_once":
        cell = max(cell, -cell - 1)
    if mode == "border" and not 0 <= cell < width:
        return None
    return min(max(cell, 0), width - 1)


def expected_word(mode, width, offset, trunc, listed, word):
    if not listed or trunc:
        return "gate_controls", None
    if (word & 0x7fffffff) > CONTROL_LIMIT:
        return "offset_fallback", None
    cell = point_cell(word, width) + offset
    index = address(cell, width, mode)
    expected = f32_bits(0.0 if index is None else 65536.0 + index)
    return "exact", expected


def verify_table(path):
    counts = Counter()
    seen = set()
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        assert tuple(reader.fieldnames) == ROW_FIELDS
        for row in reader:
            mode = row["mode"]
            width, offset, trunc, listed = [int(row[name]) for name in ROW_FIELDS[1:5]]
            assert re.fullmatch(r"[0-9a-f]{8}", row["u"]) and re.fullmatch(r"[0-9a-f]{8}", row["word"])
            u, found = (int(row[field], 16) for field in ROW_FIELDS[5:])
            key = (mode, width, offset, trunc, listed, u)
            assert key not in seen and key in expected_keys(), key
            seen.add(key)
            classification, expected = expected_word(*key)
            if expected is not None:
                assert found == expected, (path.name, key, f"{found:08x}", f"{expected:08x}")
            counts[classification] += 1
    assert seen == expected_keys() and counts == CLASS_COUNTS
    return counts


def check_containers(evidence):
    expected = {(variant, adapter, f"{mode}-{offset}-{trunc}-{listed}")
                for variant, adapter, mode, offset, trunc, listed in product(VARIANTS, ADAPTERS, MODES, OFFSETS, FLAGS, FLAGS)}
    with (evidence / "address-containers.tsv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    assert len(rows) == len(expected) == 600
    assert {(row["variant"], row["adapter"], row["fixture"]) for row in rows} == expected
    for row in rows:
        assert row["dxv"] == "passed" and int(row["bytes"]) > 0
        assert re.fullmatch(r"[0-9a-f]{64}", row["dxil_sha256"])
    return len(rows)


def verify(evidence):
    containers = check_containers(evidence)
    for variant, adapter in product(VARIANTS, ADAPTERS):
        directory = evidence / "address" / variant / adapter
        baseline = directory / "signed.tsv"
        candidate = directory / f"{variant}.tsv"
        captured = candidate.read_bytes()
        assert baseline.read_bytes() == captured, (variant, adapter, "signed/candidate address output differs")
        counts = verify_table(candidate)
        yield variant, adapter, sum(counts.values()), counts["exact"], counts["gate_controls"], \
            counts["offset_fallback"], sha256(captured).hexdigest(), containers // (len(VARIANTS) * len(ADAPTERS))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path, help="output TSV path")
    args = parser.parse_args()
    results = list(verify(args.evidence))
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("variant", "adapter", "matching_signed_rows", "exact_oracle_rows", "gate_control_rows",
                         "out_of_guard_rows", "address_table_sha256", "candidate_dxv_passed"))
        writer.writerows(results)
    print(f"{len(results)} variant/adapter comparisons, {sum(row[2] for row in results):,} identical address rows, "
          f"{sum(row[3] for row in results):,} independently checked taps and {sum(row[-1] for row in results)} DXV records")


if __name__ == "__main__":
    main()
