#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Audit the previous public fixture with the whole-round dependency check."""

from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
from runpy import run_path

from fixture import dependence_stats, group_rounds


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("fixture_source", type=Path)
    args = parser.parse_args()
    legacy = run_path(str(args.fixture_source))
    names = ("same_slot", "earlier_slot", "later_slot", "cross_lane_writes", "cross_round")
    print("fixture", *names, sep="\t")
    for shape, groups in (("short", 1), ("short", 8), ("long", 1), ("long", 8),
                          ("snapshot", 1), ("snapshot", 4)):
        streams = list(legacy["graph"](groups, shape, shape == "snapshot"))
        round_count = max(map(len, streams))
        totals = Counter()
        for group in range(groups):
            totals.update(dependence_stats(tuple(group_rounds(streams, group, round_count))))
        assert totals["earlier_slot"] or totals["later_slot"]
        assert bool(totals["same_slot"]) == (shape == "snapshot")
        print(f"{shape}-g{groups}", *(totals[column] for column in names), sep="\t")
