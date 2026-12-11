#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify normalized coordinates, mip tags and signed address-mode readbacks."""
from argparse import ArgumentParser
from collections import Counter
import csv
from pathlib import Path

from coordinate import LIMIT_BITS, addressed, bits, fixed_point_reference


def rows(path):
    with path.open(newline="") as table:
        return list(csv.DictReader(table, delimiter="\t"))


def mip_checks(directory):
    expected_counts = {"guest_listed": 3160, "guest_plain": 3160}
    by_role = {}
    for role in ("main", "corrected"):
        by_role[role] = {}
        for row in rows(directory / f"mip-{role}.tsv"):
            index = fixed_point_reference(int(row["u"], 16), int(row["width"]))
            assert index == int(row["expected_x"]), row
            assert row["selected_mip"] == row["expected_mip"], row
            key = tuple(row[k] for k in ("setup", "class", "u", "path"))
            assert key not in by_role[role], key
            by_role[role][key] = row
        modes = Counter(row["path"] for row in by_role[role].values())
        for mode, count in expected_counts.items():
            assert modes[mode] == count, (role, mode, modes[mode])
    assert by_role["main"].keys() == by_role["corrected"].keys()

    misses = {role: Counter(row["path"] for row in table.values()
                            if row["selected_x"] != row["expected_x"])
              for role, table in by_role.items()}
    for key, corrected in by_role["corrected"].items():
        if corrected["path"] != "guest_listed":
            assert corrected == by_role["main"][key], key
    expected = {"radeon": 1050, "nvidia": 476}[directory.name]
    assert misses["main"]["guest_listed"] == expected
    assert misses["corrected"]["guest_listed"] == 0
    assert misses["corrected"]["dxc_shifted"] == expected
    assert misses["corrected"]["dxc_center"] == 198
    print(f"{directory.name}: {expected} -> 0 mismatches in 3,160 listed mip reads")


def signed_checks(directory):
    def signed_rows(role):
        columns = ("mode", "dimension", "offset", "trunc", "listed", "u")
        samples = rows(directory / f"signed-{role}.tsv")
        table = {tuple(row[k] for k in columns): int(row["word"], 16) for row in samples}
        assert len(samples) == len(table) == 18360
        return table

    baseline = signed_rows("main")
    corrected = signed_rows("corrected")
    assert baseline.keys() == corrected.keys()
    counts = Counter()
    for key, readback in corrected.items():
        mode, dimension, offset, trunc, listed, coord = key
        width, offset, word = int(dimension), int(offset), int(coord, 16)
        if trunc == "1" or listed == "0":
            category = "unlisted or truncating"
            expected = baseline[key]
        elif word & 0x7fffffff > LIMIT_BITS:
            category = "outside guard"
            expected = baseline[key]
        else:
            category = "fixed-point"
            texel = fixed_point_reference(word, width)
            x = addressed(texel + offset, width, mode)
            expected = bits(0.0 if x < 0 else 65536.0 + x)
        assert readback == expected, (key, f"{readback:08x}", f"{expected:08x}")
        counts[category] += 1
    assert counts == {"fixed-point": 4365, "unlisted or truncating": 13770, "outside guard": 225}
    for category in counts:
        print(f"{directory.name}: {counts[category]:,} signed {category} reads match")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="?", default=Path(__file__).with_name("results"))
    results = parser.parse_args().results
    for adapter in ("radeon", "nvidia"):
        mip_checks(results / adapter)
        signed_checks(results / adapter)


if __name__ == "__main__":
    main()
