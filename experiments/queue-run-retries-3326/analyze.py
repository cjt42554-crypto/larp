#!/usr/bin/env python3
"""Validate all host-list preparations in order and compare within each permutation."""
from pathlib import Path
from statistics import median, quantiles
from itertools import permutations
from argparse import ArgumentParser
import csv
import re

ARMS = ("inplace", "early", "envelope", "both")
NAMES = ('retry-fanout-accept', 'retry-fanout-blocked') + ('copy48-wide', 'copy48-half', 'copy48-blocked', 'copy48-blocked-wide', 'gap-spread48', 'gap-spread256', 'gap-many-2', 'retry-left', 'copy12-wide', 'copy12-half', 'copy12-retry', 'copy12-retry-wide') + ('gap256', 'gap-ab256', 'conflict256', 'left256', 'conflict-spread256', 'left-ab256') + ('same256', 'cluster256', 'touch256', 'ab256', 'eight256', 'mixed256', 'spread256', 'spread2-48', 'same48', 'cluster48', 'ab48', 'no-write256') + ("copy2", "early-copy", "late-copy", "tiny", "sparse", "single128", "dense48", "dense256", "fill12", "fill48", "dense12",
         "multipart12", "copy12", "copy48", "run6", "run27", "overlap")
SHAPES = {
    "retry-fanout-accept": (256, 1, 1, 64, 128),
    "retry-fanout-blocked": (256, 1, 1, 64, None),
    "copy48-wide": (48, 1, 16, 4, 24),
    "copy48-half": (48, 1, 16, 4, 24),
    "copy48-blocked": (48, 1, 16, 4, None),
    "copy48-blocked-wide": (48, 1, 16, 4, None),
    "gap-spread48": (48, 1, 24, 0, 25),
    "gap-spread256": (256, 1, 24, 0, 129),
    "gap-many-2": (48, 1, 2, 0, 25),
    "retry-left": (48, 1, 24, 0, 28),
    "copy12-wide": (12, 1, 16, 4, 6),
    "copy12-half": (12, 1, 16, 4, 6),
    "copy12-retry": (12, 1, 16, 4, 7),
    "copy12-retry-wide": (12, 1, 16, 4, 7),

    "gap256": (256, 1, 24, 0, 129),
    "gap-ab256": (256, 1, 24, 0, 129),
    "conflict256": (256, 1, 24, 0, None),
    "left256": (256, 1, 24, 0, 128),
    "conflict-spread256": (256, 1, 24, 0, None),
    "left-ab256": (256, 1, 24, 0, 128),

    "same256": (256, 1, 24, 0, 128),
    "cluster256": (256, 1, 24, 0, 128),
    "touch256": (256, 1, 24, 0, 128),
    "ab256": (256, 1, 24, 0, 128),
    "eight256": (256, 1, 24, 0, 128),
    "mixed256": (256, 1, 24, 0, 128),
    "spread256": (256, 1, 24, 0, 128),
    "spread2-48": (48, 1, 2, 0, 24),
    "same48": (48, 1, 24, 0, 24),
    "cluster48": (48, 1, 24, 0, 24),
    "ab48": (48, 1, 24, 0, 24),
    "no-write256": (256, 1, 24, 0, 128),

    "copy2": (2, 1, 0, 1, 1), "early-copy": (48, 1, 24, 0, 24), "late-copy": (48, 1, 24, 0, 24),
    "tiny": (2, 1, 1, 0, 1), "sparse": (48, 1, 2, 0, 24), "single128": (128, 1, 1, 0, 64),
    "dense48": (48, 1, 24, 0, 24), "dense256": (256, 1, 24, 0, 128),
    "fill12": (12, 1, 24, 0, 6), "fill48": (48, 1, 24, 0, 24), "dense12": (12, 1, 24, 0, 6),
    "multipart12": (12, 3, 8, 0, 6), "copy12": (12, 1, 16, 4, 6), "copy48": (48, 1, 16, 4, 24),
    "run6": (12, 1, 24, 0, 7), "run27": (48, 1, 24, 0, None), "overlap": (12, 1, 16, 4, None),
}
PAIRS = ((0, 1), (0, 2), (1, 2), (0, 3), (1, 3), (2, 3))
FIELDS = "case lists parts fills copies boundaries block position method iterations elapsed_ns".split()


def load(path):
    if path.suffix == ".tsv":
        with path.open() as f:
            head, *rows = csv.reader(f, delimiter="\t")
        assert head == FIELDS
        return rows
    s = path.read_text()
    assert "host::sendprep::planner_probe::paired_host_list_preparation" in s
    assert len(re.findall(r"^test result: ok\. 1 passed; 0 failed;", s, re.M)) == 1
    return [line.split("\t")[1:] for line in s.splitlines() if line.startswith("PREP\t")]


def analyze(rows):
    assert len(rows) == len(NAMES)*24*4 == 4704
    result = []
    for i, name in enumerate(NAMES):
        count, parts, fills, copies, cut = SHAPES[name]
        bounds = f"0,{cut},{count}" if cut else f"0,{count}"
        expected_n = {"copy2": 8000, "tiny": 8000, "dense256": 18, "single128": 70}.get(name, 18 if count == 256 else 120 if count > 12 else 360)
        collected = []
        for b, order in enumerate(permutations(ARMS)):
            times = {}
            for pos, arm in enumerate(order):
                row = rows[96*i + 4*b + pos]
                assert len(row) == 11
                expected = (name, count, parts, fills, copies, bounds, b, pos, arm, expected_n)
                assert row[:-1] == list(map(str, expected)), (row, expected)
                assert int(row[-1]) > 0
                times[arm] = (int(row[-1])/expected_n, pos)
            collected.append(times)
        for x, y in PAIRS:
            a, b = ARMS[x], ARMS[y]
            values = [100*(t[b][0]/t[a][0]-1) for t in collected]
            ab = [v for v, t in zip(values, collected) if t[a][1] < t[b][1]]
            ba = [v for v, t in zip(values, collected) if t[b][1] < t[a][1]]
            assert len(ab) == len(ba) == 12
            measured = (median(t[a][0] for t in collected), median(t[b][0] for t in collected),
                        *quantiles(values, n=4, method="inclusive"), median(ab), median(ba))
            result.append((name, bounds, a, b, len(values), *(f"{v:.3f}" for v in measured), sum(v < 0 for v in values)))
    return result


def write(path, columns, rows):
    with path.open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(columns)
        w.writerows(rows)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--stock", action="store_true", help="analyze the separate main-series permutation")
    args = cli.parse_args()
    if not __debug__:
        cli.error("assertions must be enabled")
    if args.stock:
        ARMS = ("main", "inplace", "early", "both")
    rows = load(args.source)
    outcomes = analyze(rows)
    args.directory.mkdir(exist_ok=True, parents=True)
    write(args.directory / "samples.tsv", FIELDS, rows)
    write(args.directory / "summary.tsv", "case boundaries reference candidate blocks reference_ns candidate_ns q1_pct median_pct q3_pct ab_pct ba_pct lower".split(), outcomes)
    for name in NAMES:
        group = [r for r in outcomes if r[0] == name]
        print(name, group[0][5], group[0][6], group[1][6], group[3][6], group[2][8], group[5][8])
