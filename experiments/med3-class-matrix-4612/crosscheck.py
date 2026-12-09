#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Independently check the class counts with IEEE values and math predicates."""

import argparse
from collections import Counter
import math
from pathlib import Path
import struct

from inputs import HERE, rows
from score import ADAPTERS, DIFFERENCES, WAVES, native


def float_value(word):
    return struct.unpack(">f", int(word).to_bytes(4, "big"))[0]


def compare(a_bits, b_bits):
    a, b = map(float_value, (a_bits, b_bits))
    if a_bits == b_bits or (math.isnan(a) and math.isnan(b)):
        return "matches"
    if math.isnan(a) or math.isnan(b):
        return "nan_class"
    if a == b == 0:
        assert math.copysign(1, a) != math.copysign(1, b)
        return "zero_sign"
    if a == -b:
        return "infinity_sign" if math.isinf(a) else "finite_sign"
    return "other_value"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, default=HERE / "inputs")
    parser.add_argument("--runs", type=Path, default=HERE / "runs")
    parser.add_argument("--matrix", type=Path, default=HERE / "results/matrix.tsv")
    args = parser.parse_args()
    expected = native(args.inputs)
    found = {}
    for rev in ("base", "final"):
        for device in ADAPTERS:
            for wave in WAVES:
                for row in rows(args.runs / rev / f"{device}-0-{wave}-physical/readback.tsv"):
                    if row["ieee"] == "untouched":
                        continue
                    ieee = int(row["ieee"] == "on")
                    shape, case = row["shape"], row["case"]
                    actual = int(row["med3"], 16)
                    library = "dynamic" if shape == "dynamic" else "literal-zero-bounds"
                    aggregate = (rev, device, wave, ieee, library)
                    found.setdefault(aggregate, Counter())[compare(expected[wave, ieee, shape, case], actual)] += 1

    for row in rows(args.matrix):
        for rev in ("base", "final"):
            counts = found.pop((rev, row["device"], int(row["guest_wave"]), int(row["ieee"]), row["shape"]))
            assert sum(counts.values()) == int(row["samples"])
            for category in ("matches", *DIFFERENCES):
                assert counts[category] == int(row[f"{rev}_{category}"]), (row, rev, category)
    assert not found
    print("All count cells agree with the independent IEEE-value classification.")


if __name__ == "__main__":
    main()
