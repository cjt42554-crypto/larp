#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare actual f32tof16 outputs to both exact binary16 modes."""
from argparse import ArgumentParser
import csv
from fractions import Fraction
from pathlib import Path
import struct

from fixture import to_half


def identify(path):
    with path.open(newline="") as stream:
        records = [(int(row["binary32"], 16), int(row["binary16"], 16))
                   for row in csv.DictReader(stream, delimiter="\t")]
    assert len(records) == 8
    checks = {}
    for mode in ("nearest", "toward-zero"):
        checks[mode] = []
        for initial, sampled in records:
            actual_input = Fraction.from_float(struct.unpack("<f", struct.pack("<I", initial))[0])
            checks[mode].append(to_half(actual_input, mode) == sampled)
    matches = [mode for mode, agreements in checks.items() if all(agreements)]
    assert len(matches) == 1, (records, checks)
    return matches[0]


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("conversion", type=Path)
    print(identify(parser.parse_args().conversion))
