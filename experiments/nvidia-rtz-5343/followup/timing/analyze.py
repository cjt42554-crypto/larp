#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize complete AB/BA matrices from the synthetic pack fixture."""

import csv
from collections import defaultdict
from pathlib import Path
from statistics import median, quantiles
import sys


def summarize(file):
    groups = defaultdict(dict)
    with file.open(newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            work, lanes, repeat, pair, hz, a, b = map(int, (
                row["groups"], row["lanes"], row["pass"], row["pair"], row["hz"],
                row["integer_ticks"], row["candidate_ticks"],
            ))
            assert lanes == 64 * work and hz > 0 and a > 0 and b > 0
            order = row["order"]
            assert order == ("AB" if (repeat + pair) % 2 == 0 else "BA")
            assert (repeat, pair) not in groups[work]
            groups[work][repeat, pair] = (order, hz, a, b)
    assert set(groups) == {256, 4096}
    for work, records in sorted(groups.items()):
        assert set(records) == {(repeat, pair) for repeat in (0, 1) for pair in range(64)}
        frequencies = {r[1] for r in records.values()}
        assert len(frequencies) == 1
        hz = frequencies.pop()
        medians = [median(r[i] for r in records.values()) * 1e6 / hz for i in (2, 3)]
        rel = {k: 100 * (r[3] / r[2] - 1) for k, r in records.items()}
        q1, _, q3 = quantiles(rel.values(), n=4, method="inclusive")
        order_medians = [median(rel[k] for k, r in records.items() if r[0] == order) for order in ("AB", "BA")]
        pass_medians = [median(rel[k] for k in records if k[0] == repeat) for repeat in (0, 1)]
        yield (work, 64 * work, hz, len(records), *(f"{m:.3f}" for m in medians),
               *(f"{m:+.2f}" for m in (median(rel.values()), q1, q3, *order_medians, *pass_medians)))


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(("series", "groups", "lanes", "hz", "pairs", "integer_us", "candidate_us", "paired_percent",
                     "q1_percent", "q3_percent", "ab_percent", "ba_percent", "pass0_percent", "pass1_percent"))
    for arg in sys.argv[1:]:
        label, path = arg.split("=", maxsplit=1)
        writer.writerows((label, *result) for result in summarize(Path(path)))
