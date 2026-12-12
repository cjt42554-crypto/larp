"""Validate paired translation measurements and summarize elapsed time."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
from statistics import median, quantiles
import sys


def read(path, first):
    slots = {}
    with path.open(encoding="ascii", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            pair = int(row["pair"])
            role = row["version"]
            profile = row["profile"]
            key = pair, profile, role
            if (key in slots or profile not in ("amd", "nvidia") or role not in ("stock", "fix")
                    or not 1 <= pair <= 16 or row["order"] != (first if pair % 2 else first[::-1])):
                raise ValueError("duplicate, out of range, or incorrectly ordered block")
            count, elapsed, size = [int(row[k]) for k in ("translations", "elapsed_ns", "dxil_bytes")]
            if count != 2304 or elapsed <= 0 or size <= 0:
                raise ValueError("incomplete timed block")
            slots[key] = elapsed / 1e6, size
    if len(slots) != 64:
        raise ValueError("expected exactly sixteen complete pairs in each run")
    result = defaultdict(list)
    for pair in range(1, 17):
        for profile in ("amd", "nvidia"):
            a, size_a = slots[pair, profile, "stock"]
            b, size_b = slots[pair, profile, "fix"]
            if size_a != size_b:
                raise ValueError("changed total DXIL bytes")
            result[profile].append((a, b, (b / a - 1) * 100))
    return result


def summarize(directory, out):
    first = read(directory / "matched-bench.tsv", "AB")
    second = read(directory / "reversed-bench.tsv", "BA")
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(["host_profile", "run", "pairs", "stock_median_ms", "fix_median_ms",
                     "paired_p25_percent", "paired_p50_percent", "paired_p75_percent"])
    for host in ("amd", "nvidia"):
        for tag, groups in (("AB-first", first[host]), ("BA-first", second[host]),
                            ("both", first[host] + second[host])):
            a, b, relative = zip(*groups)
            numbers = [median(a), median(b), *quantiles(relative, n=4, method="inclusive")]
            writer.writerow([host, tag, len(groups), *(f"{v:.5f}" for v in numbers)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path(__file__).parent)
    summarize(parser.parse_args().directory, sys.stdout)
