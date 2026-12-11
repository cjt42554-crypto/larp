#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the captured lane-word counts and recompute their expected digests."""

import csv
from itertools import product
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from prepare import LANE_CASES, expected


def lane_digest(lanes):
    assert lanes % LANE_CASES == 0
    words = [word for lane in range(LANE_CASES) for word in expected(lane)]
    digest = 0xcbf29ce484222325
    for _ in range(lanes // LANE_CASES):
        for word in words:
            digest = ((digest ^ word) * 0x100000001b3) & 0xffffffffffffffff
    return f"{digest:016x}"


def verify():
    data = Path(__file__).resolve().parent / "data"
    result = {}
    groups = (256, 4096)
    series = ("nvidia-corrected", "nvidia-scaled", "radeon-scaled")
    digests = {g: lane_digest(g * 64) for g in groups}
    with (data / "readback.tsv").open(newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            stage = row["run"], int(row["pass"])
            group = int(row["groups"])
            lanes = int(row["lanes"])
            key = row["series"], stage, group, int(row["variant"])
            assert key not in result
            assert lanes == 64 * group
            checks = int(row["checksum_words"])
            assert checks == 4 * lanes
            assert row["digest"] == digests[group]
            result[key] = checks
    assert result.keys() == set(product(series, (("check", 0), ("time", 0), ("time", 1)), groups, (0, 1)))
    print(f"{sum(result.values()):,} lane checksum words covered by the recorded checks")


if __name__ == "__main__":
    verify()
