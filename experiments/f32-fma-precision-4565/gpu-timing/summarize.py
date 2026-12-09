"""Summarize the published paired GPU timestamp data."""

import argparse
from csv import DictReader
from pathlib import Path
from statistics import median, quantiles


def summary(path, frequency):
    with path.open() as source:
        rows = list(DictReader(source, delimiter="\t"))
    assert len(rows) == 48
    assert [int(row["round"]) for row in rows] == list(range(48))
    orders = [row["order"] for row in rows]
    assert orders.count("AB") == orders.count("BA") == 24
    assert all(a != b for a, b in zip(orders, orders[1:]))
    before, after = [[int(row[col]) for row in rows] for col in ("base_ticks", "patch_ticks")]
    assert min(before) > 0 and min(after) > 0
    ratio = [b / a for a, b in zip(before, after, strict=True)]
    by_order = [
        median(value for value, observed in zip(ratio, orders, strict=True) if order == observed)
        for order in ("AB", "BA")
    ]
    deciles = quantiles(ratio, n=10)
    microseconds = 1e6 / frequency
    print(f"{path.stem}  n={len(rows)}")
    for name, sequence in [("baseline", before), ("candidate", after)]:
        print(f"  {name}: median {median(sequence) * microseconds:.2f} us, "
              f"min {min(sequence) * microseconds:.2f} us, max {max(sequence) * microseconds:.2f} us")
    print(f"  paired: {(median(ratio) - 1):+.2%}, "
          f"p10 {(deciles[0] - 1):+.2%}, p90 {(deciles[8] - 1):+.2%}")
    print(f"  by order: AB {(by_order[0] - 1):+.2%}, BA {(by_order[1] - 1):+.2%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--frequency", type=int, default=100_000_000)
    args = parser.parse_args()
    assert args.frequency > 0
    for op in ("fma", "fmac"):
        for shape in ("dependent", "independent"):
            summary(args.directory / f"{op}-{shape}.tsv", args.frequency)
