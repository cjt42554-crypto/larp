"""Select the native normalized clamp probes and add one row-identity check per group."""

import argparse
import csv
from pathlib import Path


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("native_table", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
names = ("width32", "width32-point-mip", "width20", "width20-point-mip")
columns = ("group", "case", "width", "edge", "w0", "w1", "w2", "w3", "u", "v", "lod", "native_bits")
with args.native_table.open(newline="") as src:
    selected = [row for row in csv.DictReader(src, delimiter="\t") if row["group"] in names]
assert len(selected) == 392
groups = {}
with args.output.open("w", newline="") as output:
    test = csv.writer(output, delimiter="\t", lineterminator="\n")
    test.writerow(columns)
    for row in selected:
        row["v"] = "3e000000"
        row["native_bits"] = row["native_fixture_sampler"]
        test.writerow([row[c] for c in columns])
        groups.setdefault((row["group"], row["w0"]), row)
    assert len(groups) == 8
    for row in groups.values():
        assert row["case"] == "center-before"
        tagged = {**row, "case": "row2-center", "v": "3f200000", "native_bits": "-"}
        test.writerow([tagged[c] for c in columns])
