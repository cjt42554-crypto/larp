"""Validate paired measurements and report thread and wall time in microseconds per block."""
import argparse
import csv
from pathlib import Path
import statistics

from build import HEAD, PARENT


def validate(rows, trials, warmup, mode, partitions):
    assert len(rows) == trials
    setting_fields = ("input_fnv1a64", "ir_fnv1a64", "ramp_fnv1a64", "a_pcm_fnv1a64", "b_pcm_fnv1a64")
    settings = {tuple(row[key] for key in setting_fields) for row in rows}
    assert len(settings) == 1, (mode, partitions)
    input_hash, ir_hash, ramp_hash, a_hash, b_hash = settings.pop()
    assert (a_hash == b_hash) == (mode == "AA")
    for i, row in enumerate(rows):
        assert int(row["pair"]) == i and row["order"] == ("AB" if i % 2 == 0 else "BA")
        assert int(row["blocks"]) == 512
        assert row["avx2"] == row["fma"] == "true"
        ticket = 64 + (warmup + i + 1) * 512
        assert row["a_ticket"] == row["b_ticket"] == str(ticket)
        assert all(0 <= float(row[f"{v}_max_error"]) <= 2e-6 for v in "ab")
        assert all(int(row[f"{v}_{clock}_ns"]) > 0 for v in "ab" for clock in ("cpu", "wall"))
    return input_hash, ir_hash, ramp_hash, a_hash


def measurements(rows, clock):
    a = [int(row[f"a_{clock}_ns"]) / 1_000 / int(row["blocks"]) for row in rows]
    b = [int(row[f"b_{clock}_ns"]) / 1_000 / int(row["blocks"]) for row in rows]
    change = [100 * (right / left - 1) for left, right in zip(a, b, strict=True)]
    deciles = statistics.quantiles(change, n=10, method="inclusive")
    return statistics.median(a), statistics.median(b), statistics.median(change), deciles[0], deciles[-1]


def summary(result, writer):
    settings = dict(line.split("\t", 1) for line in (result / "settings.tsv").read_text().splitlines())
    assert settings["parent"] == PARENT and settings["head"] == HEAD
    with (result / "pairs.tsv").open(newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    assert {row["condition"] for row in rows} == {"AB", "AA"}
    assert {row["partitions"] for row in rows} == {"1", "13", "64"}
    for count in (1, 13, 64):
        ab_refs = None
        for mode in ("AB", "AA"):
            selected = [row for row in rows if row["condition"] == mode and int(row["partitions"]) == count]
            refs = validate(selected, int(settings[f"{mode.lower()}_pairs"]), int(settings["warmup_batches"]), mode, count)
            if mode == "AB":
                ab_refs = refs
            else:
                assert refs == ab_refs, (mode, count)
            worst = max(float(row[f"{v}_max_error"]) for row in selected for v in "ab")
            for clock in ("cpu", "wall"):
                values = [f"{value:.6f}" for value in measurements(selected, clock)]
                writer.writerow((result.name, settings["logical_cpu"], mode, count, len(selected), clock, *values, f"{worst:.9e}"))


if __name__ == "__main__":
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(("run", "cpu", "condition", "partitions", "pairs", "clock", "parent_us_per_block", "compared_us_per_block",
                     "paired_median_pct", "paired_p10_pct", "paired_p90_pct", "worst_pcm_error"))
    for directory in args.results:
        summary(directory, writer)
