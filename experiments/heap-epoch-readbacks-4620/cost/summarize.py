#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify interleaved sample pairs and their native-creation accounting."""

import argparse
import csv
from pathlib import Path
from statistics import median, quantiles

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("runs", type=Path, nargs="+")
args = parser.parse_args()

print("adapter\tlayout\tpairs\titerations\tbase_median_ns\tcandidate_median_ns\tpaired_median_pct\t"
      "p10_pct\tp90_pct\tAB_median_pct\tBA_median_pct\tbase_creations\tcandidate_creations")
for path in args.runs:
    with path.open() as source:
        rows = list(csv.DictReader(source, delimiter="\t"))
    layouts = {row["layout"] for row in rows}
    assert layouts in ({"empty-fit", "fragmented"}, {"empty-fit", "fragmented", "grow"})
    for layout in ("empty-fit", "fragmented", "grow"):
        if layout not in layouts:
            continue
        selected = [row for row in rows if row["layout"] == layout]
        assert len(selected) == 32
        assert [int(row["pair"]) for row in selected] == list(range(len(selected)))
        assert [row["order"] for row in selected] == ["AB", "BA"] * (len(selected) // 2)
        iterations = int(selected[0]["iterations"])
        assert all(int(row["iterations"]) == iterations for row in selected)
        before = [int(row["base_ns"]) / iterations for row in selected]
        after = [int(row["candidate_ns"]) / iterations for row in selected]
        ratio = [100 * (b / a - 1) for a, b in zip(before, after, strict=True)]
        q = quantiles(ratio, n=10, method="inclusive")
        creations = []
        for col in ("base_creations", "candidate_creations"):
            observed = [int(row[col]) for row in selected]
            assert set(observed) == {int(layout == "grow")}
            creations.append(sum(observed))
        values = [median(before), median(after), median(ratio), q[0], q[-1],
                  median(ratio[::2]), median(ratio[1::2])]
        columns = (path.parent.name, layout, len(selected), iterations,
                   *(f"{value:.3f}" for value in values), *creations)
        print("\t".join(map(str, columns)))
