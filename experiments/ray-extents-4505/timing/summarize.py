#!/usr/bin/env python3
"""Summarize paired GPU timestamps from the synthetic guard benchmark."""

import argparse
import csv
import re
import statistics
from pathlib import Path


def quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    index = probability * (len(ordered) - 1)
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def show(label: str, values: list[tuple[float, float]]) -> None:
    baseline, candidate = zip(*values)
    change = [(new / old - 1) * 100 for old, new in values]
    delta = [new - old for old, new in values]
    print(
        f"{label:34} n={len(values):3d}  "
        f"median µs {statistics.median(baseline):8.3f} → {statistics.median(candidate):8.3f}  "
        f"p95 µs {quantile(baseline, .95):8.3f} → {quantile(candidate, .95):8.3f}  "
        f"paired Δ {statistics.median(delta):+7.3f} µs  "
        f"ratio {statistics.median(change):+6.2f}% [{quantile(change, .25):+6.2f}, {quantile(change, .75):+6.2f}]"
    )


def results(folder: Path, case: str) -> list[tuple[float, float]]:
    log = (folder / "run.log").read_text()
    assert "test result: ok." in log, folder
    freqs = set(re.findall(r"FREQ timestamp_hz=(\d+)", log))
    assert len(freqs) == 1, (folder, freqs)
    scale = 1e6 / int(freqs.pop())
    path = folder / f"{case}.tsv"
    with path.open() as handle:
        pairs = [(int(row["baseline_ticks"]) * scale, int(row["candidate_ticks"]) * scale)
                 for row in csv.DictReader(handle, delimiter="\t")]
    assert len(pairs) == 48 and all(min(pair) > 0 for pair in pairs), path
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("labels", nargs="*", default=["main-1", "main-2", "main-3"])
    args = parser.parse_args()
    bench = Path(__file__).resolve().parent
    for adapter in ("nvidia", "radeon"):
        directory = bench / "results" / adapter
        for wave in (32, 64):
            for mode in ("constant-zero", "dynamic"):
                case = f"wave{wave}-{mode}"
                runs = [folder for label in args.labels if (folder := directory / label).joinpath(f"{case}.tsv").is_file()]
                if not runs:
                    continue
                pooled = []
                for run in runs:
                    pairs = results(run, case)
                    pooled.extend(pairs)
                    show(f"{adapter} {case} {run.name}", pairs)
                if len(runs) > 1:
                    show(f"{adapter} {case} pooled", pooled)


if __name__ == "__main__":
    main()
