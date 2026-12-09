#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the Wine readbacks against the exact bits uploaded to each cube subresource."""

import csv
from pathlib import Path
import sys


BITS = {
    (0, 0): 0x41800000,  # +X mip 0, 16
    (1, 0): 0x41880000,  # -X mip 0, 17
    (0, 1): 0x42000000,  # +X mip 1, 32
    (1, 1): 0x42040000,  # -X mip 1, 33
    (0, 2): 0x42400000,  # +X mip 2, 48
    (1, 2): 0x42440000,  # -X mip 2, 49
}
CASES = {(first, 3 - first, face, lod)
         for first in (0, 1) for face in (0, 1) for lod in range(3 - first)}


def read(path):
    rows = {}
    ids = set()
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            ids.add(row["pci"])
            key = tuple(int(row[field]) for field in ("most_detailed_mip", "view_mips", "face", "lod"))
            assert key not in rows, (path, key)
            rows[key] = tuple(int(row[field], 16) for field in ("expected", "dxc", "translated"))
    assert rows.keys() == CASES, (path, rows.keys())
    assert len(ids) == 1, (path, ids)
    return ids.pop(), rows


def audit(before, head):
    old_id, old = read(before)
    new_id, new = read(head)
    assert old_id == new_id
    changed = 0
    for key in sorted(CASES):
        first, _, face, lod = key
        wanted = BITS[face, first + lod]
        forced = BITS[face, first]
        assert old[key] == (wanted, wanted, wanted), (before, key, old[key], wanted)
        assert new[key] == (wanted, wanted, forced), (head, key, new[key], wanted, forced)
        changed += old[key][2] != new[key][2]
    assert changed == 6
    print(f"{old_id} controls {2 * len(CASES)}/{2 * len(CASES)}, parent {len(CASES)}/{len(CASES)}, "
          f"head {len(CASES)}/{len(CASES)} at view-relative LOD 0 ({changed} nonzero requests changed)")


if __name__ == "__main__":
    assert len(sys.argv) == 3, "Usage: audit.py BASE/rows.tsv HEAD/rows.tsv"
    audit(Path(sys.argv[1]), Path(sys.argv[2]))
