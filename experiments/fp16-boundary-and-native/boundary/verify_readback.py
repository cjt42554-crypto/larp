#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify that both versions returned every expected word on each adapter."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("root", type=Path, default=Path("results"), nargs="?")
args = parser.parse_args()

print("adapter\tscenario\tshader\tbytes\tsha256_both")
counts = {"base": [0, 0], "candidate": [0, 0]}
for adapter, width in (("radeon", 64), ("nvidia", 32)):
    for scenario, cells in (("plain", 6), ("half-clamp", 2)):
        root = args.root / adapter
        base, candidate = (root / variant / scenario for variant in ("base", "candidate"))
        for variant, folder in (("base", base), ("candidate", candidate)):
            table = folder / "comparison.tsv"
            with table.open() as file:
                rows = list(csv.DictReader(file, delimiter="\t"))
            assert len(rows) == cells
            for row in rows:
                assert sum(int(row[col]) for col in ("low_mismatch", "high_mismatch", "preserved_mismatch")) == 0
                arithmetic, preserved = (int(row[col]) for col in ("arithmetic_checks", "preserved_checks"))
                assert arithmetic == width * 3305 * (1 if preserved else 2)
                assert preserved in (0, width * 3305)
                counts[variant][0] += arithmetic
                counts[variant][1] += preserved
        names = sorted(p.name for p in base.glob("*.bin"))
        assert len(names) == cells + 1
        for name in names:
            a, b = (p.joinpath(name).read_bytes() for p in (base, candidate))
            assert a == b, (adapter, scenario, name)
            assert len(a) == width * 4 * (1 if name == "lane-control.bin" else 3305)
            print("\t".join(map(str, (adapter, scenario, name, len(a), sha256(a).hexdigest()))))
assert counts["base"] == counts["candidate"] == [3172800, 1903680], counts

for adapter in ("radeon", "nvidia"):
    for profile in ("ordinary", "midpoints"):
        root = args.root / adapter / f"timing-{profile}"
        for shape in ("dependent", "independent"):
            a, b = (root.joinpath(f"{shape}.{variant}.bin").read_bytes()
                    for variant in ("base", "patch"))
            assert a == b and len(a) == 32768 * 16, (adapter, profile, shape)
            print("\t".join(map(str, (adapter, profile, shape, len(a), sha256(a).hexdigest()))))
