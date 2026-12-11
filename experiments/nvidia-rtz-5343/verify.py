#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the recorded conversions against an independent integer half grid."""

from bisect import bisect_right
from collections import defaultdict
import csv
from pathlib import Path
import sys


def half_units(bits):
    """Magnitude in units of 2**-149, one binary32 subnormal step."""
    exponent, fraction = bits >> 10, bits & 1023
    if exponent == 0:
        return fraction << 125
    return (1024 + fraction) << (exponent + 124)


MAX_HALF = 0x7bff
GRID = tuple(half_units(bits) for bits in range(MAX_HALF + 1))
# The next hypothetical finite encoding is 65536. RNE produces infinity if
# it selects this point, including the midpoint at 65520.
FIRST_OVERFLOW = half_units(MAX_HALF + 1)


def oracle(bits):
    sign = (bits >> 16) & 0x8000
    exponent, fraction = (bits >> 23) & 255, bits & 0x7fffff
    assert exponent < 255
    value = fraction if exponent == 0 else (0x800000 + fraction) << (exponent - 1)
    lower = bisect_right(GRID, value) - 1
    upper = GRID[lower + 1] if lower < MAX_HALF else FIRST_OVERFLOW
    offset2 = 2 * (value - GRID[lower])
    gap = upper - GRID[lower]
    increments = offset2 > gap or (offset2 == gap and lower % 2 == 1)
    return sign | lower, sign | (lower + int(increments))


PROGRAMS = ("packed", "mode-rtz", "mode-rne")
RUNS = (("nvidia", "unset"), ("nvidia", "1"), ("radeon", "unset"), ("radeon", "1"))
MAGNITUDES = {0x3f800000 + i * 0x800 for i in range(9)} | {0x33c00000, 0x4788b800}
INPUTS = MAGNITUDES | {x | 0x80000000 for x in MAGNITUDES}


def read_rows(file):
    with file.open(newline="") as handle:
        yield from csv.DictReader(handle, delimiter="\t")


def readback(path):
    runs = defaultdict(dict)
    for row in read_rows(path):
        group = (row["gpu"], row["env"], row["path"])
        value, got, rtz, rne = (int(row[key], 16) for key in ("input", "result", "rtz", "rne"))
        assert value not in runs[group]
        assert (rtz, rne) == oracle(value)
        nearest = row["path"] == "mode-rne" or group[:2] == ("nvidia", "1")
        assert got == (rne if nearest else rtz), (group, value, got, rtz, rne)
        runs[group][value] = (got, rtz, rne)
    assert runs.keys() == {(gpu, env, program) for gpu, env in RUNS for program in PROGRAMS}
    for group in runs:
        samples = runs[group]
        assert samples.keys() == INPUTS
        print(*group, len(samples), sum(g != z for g, z, _ in samples.values()),
              sum(g != n for g, _, n in samples.values()), sep="\t")


def shaders(path):
    records = {}
    for row in read_rows(path):
        key = row["gpu"], row["env"], row["path"]
        assert key not in records
        native = (key[:2] == ("nvidia", "1")) and key[2] != "mode-rne"
        calls = (2 if key[2] == "packed" else 1) if native else 0
        assert int(row["dxil_legacy"]) == calls and int(row["spirv_pack"]) == calls
        assert row["dxv"] == "PASS"
        records[key] = row["emitted_dxil_sha256"]
    assert records.keys() == {(gpu, env, program) for gpu, env in RUNS for program in PROGRAMS}
    for program in PROGRAMS:
        assert records["radeon", "unset", program] == records["radeon", "1", program]
        matches = records["nvidia", "unset", program] == records["nvidia", "1", program]
        assert matches == (program == "mode-rne")


if __name__ == "__main__":
    data = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "data"
    shaders(data / "shaders.tsv")
    print("gpu\tenv\tpath\tinputs\trtz_mismatches\trne_mismatches")
    readback(data / "readback.tsv")
