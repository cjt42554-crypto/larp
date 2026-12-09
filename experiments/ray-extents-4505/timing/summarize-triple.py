#!/usr/bin/env python3
"""Summarize synchronized A/B/C timestamp rounds."""

import argparse
import csv
import itertools
import re
import statistics
from collections import Counter
from pathlib import Path

from summarize import quantile


COLUMNS = ("baseline_ticks", "candidate_ticks", "optimized_ticks")
EXPECTED_ORDERS = Counter({"".join(order): 8 for order in itertools.permutations("ABC")})


def read_run(folder: Path, case: str) -> list[tuple[float, float, float]]:
    log = (folder / "run.log").read_text()
    assert "test result: ok." in log, folder
    stamps = set(re.findall(r"FREQ timestamp_hz=(\d+)", log))
    assert len(stamps) == 1, (folder, stamps)
    scale = 1e6 / int(stamps.pop())
    with (folder / f"{case}.tsv").open() as handle:
        raw = list(csv.DictReader(handle, delimiter="\t"))
    counts = Counter(row["order"] for row in raw)
    assert counts == EXPECTED_ORDERS, (folder, counts)
    return [tuple(int(row[column]) * scale for column in COLUMNS) for row in raw]


def print_stats(label: str, samples: list[tuple[float, float, float]], third: str) -> None:
    values = list(zip(*samples))
    medians = [statistics.median(column) for column in values]
    tails = [quantile(column, 0.95) for column in values]
    print(f"{label:34} n={len(samples):3d}  medians µs " + " → ".join(f"{value:8.3f}" for value in medians))
    print(" " * 45 + "p95 µs " + " → ".join(f"{value:8.3f}" for value in tails))
    for label, start, end in (("B/A", 0, 1), (f"{third}/A", 0, 2), (f"{third}/B", 1, 2)):
        ratio = [(row[end] / row[start] - 1) * 100 for row in samples]
        diffs = [row[end] - row[start] for row in samples]
        print(
            " " * 45
            + f"{label} {statistics.median(ratio):+7.2f}% "
            + f"[{quantile(ratio, .25):+7.2f}, {quantile(ratio, .75):+7.2f}] "
            + f"median Δ {statistics.median(diffs):+7.3f} µs"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("labels", nargs="*", default=["abc-1", "abc-2"])
    parser.add_argument("--third", default="C", help="name of the recorder's third slot")
    args = parser.parse_args()
    bench = Path(__file__).resolve().parent
    for adapter in ("nvidia", "radeon"):
        directory = bench / "results" / adapter
        for wave in (32, 64):
            for mode in ("constant-zero", "dynamic"):
                case = f"wave{wave}-{mode}"
                pooled = []
                runs = [directory / label for label in args.labels]
                for run in runs:
                    if not (run / f"{case}.tsv").is_file():
                        continue
                    samples = read_run(run, case)
                    pooled.extend(samples)
                    print_stats(f"{adapter} {case} {run.name}", samples, args.third)
                if pooled and len(pooled) > 48:
                    print_stats(f"{adapter} {case} pooled", pooled, args.third)


if __name__ == "__main__":
    main()
