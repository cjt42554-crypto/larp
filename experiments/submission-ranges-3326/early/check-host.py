#!/usr/bin/env python3
"""Validate a complete production planner test receipt and calculate paired results."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import median, quantiles
import csv
import re

CASES = {
    "fill12": (12, 1, 24, 0, "0,6,12"),
    "fill48": (48, 1, 24, 0, "0,24,48"),
    "dense12": (12, 1, 24, 0, "0,6,12"),
    "multipart12": (12, 3, 8, 0, "0,6,12"),
    "copy12": (12, 1, 16, 4, "0,6,12"),
    "copy48": (48, 1, 16, 4, "0,24,48"),
    "run6": (12, 1, 24, 0, "0,7,12"),
    "run27": (48, 1, 24, 0, "0,48"),
    "overlap": (12, 1, 16, 4, "0,12"),
}
FIELDS = "case lists parts fills copies boundaries pair position version iterations elapsed_ns".split()
ARMS = ("upstream", "candidate")


def capture(path):
    full = path.read_text(errors="replace")
    assert len(re.findall(r"^test result: ok\. 1 passed; 0 failed;", full, re.MULTILINE)) == 1
    assert "host::sendprep::planner_probe::paired_host_list_preparation" in full
    return [line.split("\t")[1:] for line in full.splitlines() if line.startswith("PREP\t")]


def analyze(rows):
    assert len(rows) == len(CASES) * 40
    summary = []
    for i, (name, expected) in enumerate(CASES.items()):
        durations = {who: [] for who in ARMS}
        diff = []
        for b in range(20):
            for pos in range(2):
                row = rows[i*40 + 2*b + pos]
                case, n, parts, fill, copies, bounds, pair, where, variant, count, elapsed = row
                assert case == name
                assert (int(n), int(parts), int(fill), int(copies), bounds) == expected
                assert (int(pair), int(where), variant) == (b, pos, ARMS[(b + pos) % 2])
                assert int(count) == (120 if int(n) > 12 else 360)
                assert int(elapsed) > 0
                durations[variant].append(int(elapsed) / int(count))
            diff.append(100.0*(durations["candidate"][-1]/durations["upstream"][-1]-1))
        quartiles = quantiles(diff, n=4, method="inclusive")
        values = (median(durations["upstream"]), median(durations["candidate"]),
                  *quartiles, median(diff[::2]), median(diff[1::2]))
        summary.append((name, expected[-1], len(diff), *(f"{v:.3f}" for v in values), sum(d < 0 for d in diff)))
    return summary


def write(path, header, data):
    with path.open("w", newline="") as file:
        out = csv.writer(file, delimiter="\t", lineterminator="\n")
        out.writerow(header)
        out.writerows(data)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    if args.input.suffix == ".tsv":
        with args.input.open() as f:
            header, *rows = csv.reader(f, delimiter="\t")
        assert header == FIELDS
    else:
        rows = capture(args.input)
    result = analyze(rows)
    args.directory.mkdir(exist_ok=True, parents=True)
    write(args.directory / "samples.tsv", FIELDS, rows)
    write(args.directory / "summary.tsv",
          "case boundaries pairs upstream_ns candidate_ns q1_pct median_pct q3_pct ab_pct ba_pct lower".split(), result)
    for entry in result:
        print(entry[0], entry[3], entry[4], entry[6], entry[-1])
