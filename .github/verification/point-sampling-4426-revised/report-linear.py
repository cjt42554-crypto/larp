"""Check the completeness of a mip-linear texture readback."""

import argparse
import csv
from pathlib import Path
import sys


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("table", type=Path)
parser.add_argument("variant", choices=("base", "head", "step", "review", "revised"))
options = parser.parse_args()
with options.table.open(newline="") as table:
    rows = list(csv.DictReader(table, delimiter="\t"))

expected = {(case, lod, path) for case in ("well_below", "near_shared_edge", "well_above")
            for lod in ("3e800000", "3f400000")
            for path in (("guest", "dxc") if options.variant == "base" else ("guest",))}
actual = {(r["case"], r["lod_bits"], r["path"]) for r in rows}
assert len(rows) == len(expected) and actual == expected
assert all(r["value_bits"] == r["want_bits"] for r in rows if r["case"] != "near_shared_edge")
primary = (r for r in rows if r["case"] == "near_shared_edge")
writer = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys(), delimiter="\t", lineterminator="\n")
writer.writeheader()
writer.writerows(primary)
