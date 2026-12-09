"""Check the completeness of readback data and report matches to the model."""

import argparse
from collections import defaultdict
import csv
from pathlib import Path


def read_tsv(path):
    with path.open(newline="") as table:
        return list(csv.DictReader(table, delimiter="\t"))


def key(row):
    return tuple(row[k] for k in ("case", "type", "u_bits", "lod_bits"))


def compare(inputs, readback, variant, expected_count=286):
    expected = {key(row): (row["want_mip"], row["want_x"]) for row in inputs}
    assert len(expected) == len(inputs) == expected_count
    seen = defaultdict(set)
    counts = defaultdict(lambda: [0, 0, 0])
    for row in readback:
        k = key(row)
        by_path = seen[row["path"]]
        assert k not in by_path, ("duplicate", k)
        by_path.add(k)
        assert expected[k] == (row["want_mip"], row["want_x"])
        assert int(row["mip"]) < 4 and int(row["x"]) < (80 >> int(row["mip"]))
        count = counts[row["path"], row["case"], row["type"]]
        count[0] += 1
        count[1] += int(row["mip"] == row["want_mip"])
        count[2] += int((row["mip"], row["x"]) == expected[k])
    assert set(seen) == ({"guest", "dxc"} if variant == "base" else {"guest"})
    assert all(keys == expected.keys() for keys in seen.values()), "incomplete readback"
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("readback", type=Path)
    parser.add_argument("variant", choices=("base", "head", "step", "review", "revised"))
    parser.add_argument("--expect", type=int, default=286)
    options = parser.parse_args()
    counts = compare(read_tsv(options.input), read_tsv(options.readback), options.variant, options.expect)
    print("path\tcase\ttype\tsamples\tmip-matches\ttexel-matches")
    for k, count in sorted(counts.items()):
        print(*k, *count, sep="\t")
