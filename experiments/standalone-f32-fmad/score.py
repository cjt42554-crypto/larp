"""Validate the independent finite FMA readbacks against exact binary32 RNE."""

import argparse
import csv
from pathlib import Path
import sys

from fp_oracle import cases, model


VARIANTS = ("mad", "precise-mad", "precise-separate")


def reference():
    for name, x in cases()[:51]:
        yield name, x, *(model(*x, fused=fused, legacy=False) for fused in (True, False))


def score(path, vectors):
    with path.open() as source:
        data = list(csv.DictReader(source, delimiter="\t"))
    assert len(data) == len(vectors) * len(VARIANTS), (path, len(data))
    for variant in VARIANTS:
        rows = [row for row in data if row["path"] == variant]
        fused_hits = separate_hits = outside = 0
        for index, ((_, expected, fused, separate), row) in enumerate(zip(vectors, rows, strict=True)):
            measured_input = tuple(int(row[key], 16) for key in "abc")
            assert int(row["case"]) == index and measured_input == expected, (path, variant, index)
            value = int(row["result"], 16)
            fused_hits += value == fused
            separate_hits += value == separate
            outside += value not in (fused, separate)
        yield variant, len(vectors), fused_hits, separate_hits, outside


parser = argparse.ArgumentParser()
parser.add_argument("readbacks", nargs="*", type=Path)
args = parser.parse_args()
vectors = list(reference())
writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
if args.readbacks:
    writer.writerow(("run", "variant", "finite_inputs", "fused_matches", "separate_matches", "matches_neither"))
    for path in args.readbacks:
        label = path.stem if path.stem != "readback" else path.parent.name
        for row in score(path, vectors):
            writer.writerow((label, *row))
else:
    writer.writerow(("case", "label", "a", "b", "c", "fused", "separate"))
    for index, (label, operands, fused, separate) in enumerate(vectors):
        writer.writerow((index, label, *(f"{x:08x}" for x in (*operands, fused, separate))))
