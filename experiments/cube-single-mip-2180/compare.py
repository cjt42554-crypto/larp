#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the owned cube readbacks against an independent view-range oracle."""

import argparse
import csv
import struct
from pathlib import Path


CASE_FIELDS = ("resource_mips", "most_detailed_mip", "view_mips", "face", "lod")
VIEWS = ((1, 0, 1), (3, 0, 1), (3, 1, 1), (3, 2, 1), (3, 0, 3), (3, 1, 2))
DEVICES = {"radeon": "1002:13c0", "nvidia": "10de:2d59"}


def bits(value):
    return struct.pack(">f", value).hex()


def load(path, adapter):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    by_case = {}
    for row in rows:
        case = tuple(int(row[field]) for field in CASE_FIELDS)
        assert row["pci"] == adapter, row
        assert case not in by_case, case
        by_case[case] = row
    assert by_case.keys() == {view + (face, lod) for view in VIEWS for face in range(2) for lod in range(3)}
    return by_case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path)
    args = parser.parse_args()
    columns = ("gpu", "scope", "sample_requests", "unchanged", "changed", "base_matches_dxc", "pr_matches_dxc")
    print("\t".join(columns))
    for device, pci in DEVICES.items():
        base, candidate = [load(args.samples / device / side / "rows.tsv", pci) for side in ("base", "pr")]
        for scope, select in (
            ("single-mip-resource", lambda resource, count: resource == 1),
            ("single-mip-subview", lambda resource, count: resource == 3 and count == 1),
            ("multi-mip-view", lambda resource, count: count > 1),
            ("all", lambda resource, count: True),
        ):
            cases = [(r, first, n, face, lod) for r, first, n, face, lod in base if select(r, n)]
            candidate_matches = 0
            for case in cases:
                _, first, count, face, lod = case
                a = base[case]
                b = candidate[case]
                expected = bits((1 + first + min(lod, count - 1)) * 16 + face)
                forced = bits((1 + first) * 16 + face)
                assert a["expected"] == b["expected"] == a["dxc"] == b["dxc"] == a["translated"] == expected, case
                assert b["translated"] == forced, case
                candidate_matches += b["translated"] == expected
            print("\t".join(map(str, (device, scope, len(cases), candidate_matches,
                                     len(cases) - candidate_matches, len(cases), candidate_matches))))


if __name__ == "__main__":
    main()
