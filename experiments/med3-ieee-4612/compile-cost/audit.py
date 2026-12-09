"""Recompute the bundled timing summaries and cross-check the DXIL records."""

from collections import defaultdict
import csv
from pathlib import Path
from statistics import median

from measure import percentile


def rows(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def key(row):
    return row["host_profile"], row["float_mask"], row["case"]


def verify(root, name, expected):
    directory = root / name
    summary = {key(row): row for row in rows(directory / "summary.tsv")}
    samples = defaultdict(list)
    for row in rows(directory / "pairs.tsv"):
        samples[key(row)].append(row)
    assert len(summary) == expected and samples.keys() == summary.keys()
    for selector, row in summary.items():
        pairs = samples[selector]
        batch = int(row["batch"])
        assert len(pairs) == int(row["pairs"]) == 80
        for i, pair in enumerate(pairs):
            assert int(pair["pair"]) == i and int(pair["batch"]) == batch == 192
            assert pair["first"] == ("fixed" if i % 2 else "baseline")
        baseline = [int(pair["baseline_ns"]) for pair in pairs]
        fixed = [int(pair["fixed_ns"]) for pair in pairs]
        paired = [100 * (after / before - 1) for before, after in zip(baseline, fixed, strict=True)]
        stats = {
            "baseline_median_us": f"{median(baseline) / batch / 1000:.6f}",
            "fixed_median_us": f"{median(fixed) / batch / 1000:.6f}",
            "paired_median_pct": f"{median(paired):.5f}",
            "paired_p10_pct": f"{percentile(paired, 0.10):.5f}",
            "paired_p90_pct": f"{percentile(paired, 0.90):.5f}",
        }
        assert all(row[field] == value for field, value in stats.items()), selector
        same = row["baseline_sha256"] == row["fixed_sha256"]
        assert same == bool(int(row["byte_identical"]))
        if name == "self-control":
            assert same and row["baseline_bytes"] == row["fixed_bytes"]
    print(f"{name}: {len(summary)} configurations, {sum(map(len, samples.values()))} paired batches")
    return summary


def main():
    root = Path(__file__).resolve().parent
    primary = verify(root, "primary", 29)
    self_control = verify(root, "self-control", 5)
    repeat = verify(root, "repeated", 7)
    expected = {row[f"{variant}_sha256"] for row in primary.values() for variant in ("baseline", "fixed")}
    validated = {row["sha256"] for row in rows(root / "verified.tsv") if row["result"] == "pass"}
    assert expected == validated and len(validated) == 14
    for selector, row in self_control.items():
        assert row["baseline_sha256"] == primary[selector]["baseline_sha256"]
    for selector, row in repeat.items():
        for variant in ("baseline", "fixed"):
            assert row[f"{variant}_sha256"] == primary[selector][f"{variant}_sha256"]
    assert sum(int(row["byte_identical"]) for row in primary.values()) == 20
    print("20 byte-identical configurations; 14 unique DXV validation records")


if __name__ == "__main__":
    main()
