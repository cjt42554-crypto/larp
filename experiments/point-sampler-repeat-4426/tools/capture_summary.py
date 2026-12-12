#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the sample matrix and summarize paired GPU timestamp deltas."""

import csv
from collections import defaultdict
from itertools import product
from pathlib import Path
from statistics import median, quantiles
import sys


CASES = frozenset((width, height, taps, groups)
                  for (width, height), taps, groups in product(((80, 48), (96, 56)), (1, 4), (4096, 16384)))
PASS_KEYS = frozenset(product((0, 1), range(64)))


def capture(path):
    rows = defaultdict(dict)
    with path.open(newline="") as infile:
        for row in csv.DictReader(infile, delimiter="\t"):
            key = tuple(int(row[col]) for col in ("width", "height", "taps", "groups"))
            stage, pair = (int(row[col]) for col in ("pass", "pair"))
            assert (stage, pair) not in rows[key]
            order = row["order"]
            assert order == ("AB" if (stage + pair) % 2 == 0 else "BA")
            hz, signed, hybrid = (int(row[col]) for col in ("hz", "signed_ticks", "hybrid_ticks"))
            assert hz > 0 and signed > 0 and hybrid > 0
            rows[key][stage, pair] = (order, hz, signed, hybrid)
    assert rows.keys() == CASES
    for measurements in rows.values():
        assert measurements.keys() == PASS_KEYS
    return rows


def summarize(path):
    for case, block in sorted(capture(path).items()):
        _, _, _, groups = case
        hz = {row[1] for row in block.values()}
        assert len(hz) == 1
        hz = hz.pop()
        signed_us = median(row[2] for row in block.values()) * 1e6 / hz
        hybrid_us = median(row[3] for row in block.values()) * 1e6 / hz
        change = {i: 100 * (b / a - 1) for i, (_, _, a, b) in block.items()}
        q1, _, q3 = quantiles(change.values(), n=4, method="inclusive")
        by_order = {order: [change[i] for i in block if block[i][0] == order] for order in ("AB", "BA")}
        assert all(len(samples) == 64 for samples in by_order.values())
        by_pass = [median(change[i] for i in block if i[0] == stage) for stage in (0, 1)]
        yield (*case, groups * 64, hz, len(block),
               f"{signed_us:.3f}", f"{hybrid_us:.3f}", f"{median(change.values()):+.2f}",
               f"{q1:+.2f}", f"{q3:+.2f}",
               *(f"{median(samples):+.2f}" for samples in by_order.values()),
               *(f"{med:+.2f}" for med in by_pass))


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(("capture", "width", "height", "taps", "groups", "threads", "hz", "pairs", "signed_median_us",
                     "hybrid_median_us", "paired_percent", "q1_percent", "q3_percent", "ab_percent",
                     "ba_percent", "pass0_percent", "pass1_percent"))
    for arg in sys.argv[1:]:
        name, raw = arg.split("=", maxsplit=1)
        writer.writerows((name, *row) for row in summarize(Path(raw)))
